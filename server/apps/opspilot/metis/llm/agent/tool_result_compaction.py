"""面向模型上下文的结果摘要。原始取证、修复和报告明细由执行层保留。"""

from __future__ import annotations

import json
from typing import Any

_TRUNCATION_SUFFIX = "\n...(truncated)"
_POD_LOG_COMPACT_HINT = "【日志已按 RCA 压缩，禁止为获取更多行再次调用本工具。】\n"
_POD_LOG_EARLIER_OMITTED = "...(earlier logs omitted)\n"


def _json_object(text: str) -> dict | None:
    try:
        value = json.loads(text)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return None
    return value if isinstance(value, dict) else None


def truncate_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    keep = max(0, max_chars - len(_TRUNCATION_SUFFIX))
    return text[:keep] + _TRUNCATION_SUFFIX


def compact_kubernetes_pod_log_content(content: str, max_chars: int) -> str:
    """日志压缩保留尾部错误，避免头部截断诱使模型降低 lines 重拉。"""
    if max_chars <= 0 or len(content) <= max_chars:
        return content
    prefix = _POD_LOG_COMPACT_HINT
    omitted = _POD_LOG_EARLIER_OMITTED
    budget = max_chars - len(prefix) - len(omitted)
    if budget <= 0:
        return content[-max_chars:]
    return prefix + omitted + content[-budget:]


def compact_pod_restart_evidence_content(content: str, max_chars: int) -> str:
    """取证包优先保住 clock / last_state / previous_tail，避免头截断丢掉死前日志。"""
    if max_chars <= 0 or len(content) <= max_chars:
        return content
    parsed = _json_object(content)
    if parsed is None:
        return compact_kubernetes_pod_log_content(content, max_chars)
    logs = parsed.get("logs") if isinstance(parsed.get("logs"), dict) else {}
    previous = logs.get("previous_tail") if isinstance(logs.get("previous_tail"), dict) else {}
    raw_previous = str(previous.get("content") or "")
    events = (parsed.get("events") or [])[:5] if isinstance(parsed.get("events"), list) else []

    def _serialized(prev_budget: int, event_items: list) -> str:
        compact = {
            "pod_name": parsed.get("pod_name"),
            "namespace": parsed.get("namespace"),
            "container": parsed.get("container"),
            "phase": parsed.get("phase"),
            "ready": parsed.get("ready"),
            "restart_count": parsed.get("restart_count"),
            "clock": parsed.get("clock"),
            "last_state": parsed.get("last_state"),
            "events": event_items,
            "logs": {
                "previous_tail": {
                    "role": "previous_tail",
                    "available": previous.get("available"),
                    "skipped": previous.get("skipped"),
                    "why": previous.get("why"),
                    "content": compact_kubernetes_pod_log_content(raw_previous, prev_budget) if prev_budget else "",
                },
                "current_tail": {"skipped": True, "why": "压缩时省略；未就绪对照以 last_state/事件为准"},
                "current_head": {"skipped": True, "why": "重启取证默认不取当前轮开头"},
            },
            "missing": parsed.get("missing") or [],
            "_compacted": True,
        }
        return json.dumps(compact, ensure_ascii=False)

    for event_items, budget in (
        (events, max(200, max_chars // 2)),
        (events[:1], max(200, max_chars // 3)),
        ([], 200),
        ([], 80),
        ([], 0),
    ):
        serialized = _serialized(budget, event_items)
        if len(serialized) <= max_chars:
            return serialized
    return serialized


def _summarize_issue(item: dict) -> dict:
    workloads = item.get("workloads")
    if not isinstance(workloads, list):
        workloads = []
    return {
        "severity": item.get("severity"),
        "issue": item.get("issue"),
        "count": item.get("count"),
        "workloads": workloads[:3],
        "workloads_truncated": len(workloads) > 3,
    }


def compact_analyze_deployment_tool_content(content: str, max_chars: int) -> str:
    """把配置分析结果压成仍可 JSON 解析的摘要，避免中段截断破坏修复闭环语义。

    模型侧只需要统计与问题类型；完整 workload 明细已在 execution 缓存中，
    由后端确定性修复工作流消费，不应因 8K 窗口压缩而诱使模型重跑 analyze。
    """
    if max_chars <= 0 or len(content) <= max_chars:
        return content
    parsed = _json_object(content)
    if parsed is None:
        return truncate_text(content, max_chars)

    issues = parsed.get("issues_detail")
    compact_issues = [_summarize_issue(item) for item in issues if isinstance(item, dict)] if isinstance(issues, list) else []
    compact: dict[str, Any] = {
        key: parsed.get(key)
        for key in (
            "cluster_name",
            "scope",
            "total",
            "healthy",
            "problematic",
            "offset",
            "limit",
            "returned",
            "has_more",
            "_report_emitted_capability",
        )
        if key in parsed
    }
    compact["issues_detail"] = compact_issues
    compact["_deployments_full_omitted"] = True
    hint = str(parsed.get("_next_step_hint") or "").strip()
    compact["_next_step_hint"] = (
        (hint + " " if hint else "") + "完整明细已由后端缓存；结构化报告与修复展示方式由后端自动推进。"
        "不要因 workloads 列表缩短而重跑 analyze_deployment_configurations，"
        "也不要声称 issues_detail 被截断导致无法继续。"
    )

    serialized = json.dumps(compact, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return serialized

    # 先扣除空数组和截断标志的开销，再按 JSON 默认分隔符 ", " 计入能放下的最长前缀。
    if compact_issues:
        kept = []
        compact["issues_detail"] = kept
        compact["issues_detail_truncated"] = True
        remaining = max_chars - len(json.dumps(compact, ensure_ascii=False))
        if remaining >= 0:
            for issue in compact_issues:
                remaining -= len(json.dumps(issue, ensure_ascii=False)) + (2 if kept else 0)
                if remaining < 0:
                    break
                kept.append(issue)
            return json.dumps(compact, ensure_ascii=False)

    minimal = {
        "cluster_name": compact.get("cluster_name"),
        "total": compact.get("total"),
        "healthy": compact.get("healthy"),
        "problematic": compact.get("problematic"),
        "issues_detail": [],
        "_deployments_full_omitted": True,
        "_report_emitted_capability": compact.get("_report_emitted_capability"),
        "_next_step_hint": (
            "分析已完成且结构化报告已由界面展示；完整明细在后端缓存。不要重跑 analyze，不要输出 Markdown 报告正文；等待后端推进修复展示。"
        ),
    }
    serialized = json.dumps(minimal, ensure_ascii=False)
    return serialized if len(serialized) <= max_chars else truncate_text(serialized, max_chars)


def compact_skill_ok_json_tool_content(content: str, max_chars: int) -> str:
    """压缩技能包 ``{"ok":true,"data":{"entries":[...]}}`` 结果,优先保住全部条目。

    分步执行默认只留约 1500 字;完整 AD 属性会把列表砍在半截,模型就输出「第 N 条截断」。
    """
    if max_chars <= 0 or len(content) <= max_chars:
        return content

    text = content.strip()
    # LocalShellBackend 非 0 退出会追加 "Exit code: N"
    for marker in ("\n\nExit code:", "\nExit code:"):
        if marker in text:
            text = text.split(marker, 1)[0].strip()

    payload = _json_object(text)
    data = payload.get("data") if payload and payload.get("ok") is True else None
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return truncate_text(content, max_chars)

    preferred_keys = (
        "sAMAccountName",
        "cn",
        "displayName",
        "mail",
        "distinguishedName",
        "userPrincipalName",
        "operatingSystem",
        "objectClass",
        "userAccountControl",
        "description",
    )

    def candidates():
        # 非对象条目仍按原约定在展开映射时抛错，不能静默丢弃。
        for keys in (preferred_keys, preferred_keys[:4]):
            yield [
                {k: entry[k] for k in keys if k in entry and entry[k] not in (None, "", [])} if isinstance(entry, dict) else {**entry}
                for entry in entries
            ]
        yield [item.get("sAMAccountName") or item.get("cn") or item.get("displayName") or item.get("distinguishedName") for item in entries]

    summary = {
        "type": data.get("type"),
        "query": data.get("query"),
        "base_dn": data.get("base_dn"),
        "count": data.get("count", len(entries)),
        "entries": [],
        "_entries_compacted": True,
    }

    def serialize() -> str:
        return json.dumps({"ok": True, "data": summary}, ensure_ascii=False, separators=(",", ":"))

    for candidate in candidates():
        summary["entries"] = candidate
        serialized = serialize()
        if len(serialized) <= max_chars:
            return serialized
    del summary["base_dn"]
    summary["entries"] = summary["entries"][: max(1, max_chars // 40)]
    summary["_truncated"] = True
    return truncate_text(serialize(), max_chars)
