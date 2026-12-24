"""把技能上已保存的 CMDB、告警、日志、作业和监控工具换成内置 HTTP 工具。"""

from apps.opspilot.services.builtin_tools import (
    BUILTIN_ALERTS_TOOL_ID,
    BUILTIN_CMDB_TOOL_ID,
    BUILTIN_JOB_MGMT_TOOL_ID,
    BUILTIN_LOG_TOOL_ID,
    BUILTIN_MONITOR_TOOL_ID,
    BUILTIN_MONITOR_TOOL_NAME,
    BUILTIN_OPENAPI_HTTP_TOOL_ID,
    BUILTIN_OPENAPI_HTTP_TOOL_NAME,
)

_REPLACED_IDS = {
    BUILTIN_CMDB_TOOL_ID,
    BUILTIN_ALERTS_TOOL_ID,
    BUILTIN_LOG_TOOL_ID,
    BUILTIN_JOB_MGMT_TOOL_ID,
    BUILTIN_MONITOR_TOOL_ID,
}
_REPLACED_NAMES = {"cmdb", "alerts", "log", "job_mgmt", BUILTIN_MONITOR_TOOL_NAME}


def http_tool_entry() -> dict:
    return {"id": BUILTIN_OPENAPI_HTTP_TOOL_ID, "name": BUILTIN_OPENAPI_HTTP_TOOL_NAME, "kwargs": []}


def rewrite_skill_builtin_tools(tools):
    """CMDB、告警、日志、作业和监控换成 HTTP 工具。"""
    if not isinstance(tools, list):
        return tools
    kept = []
    needs_http = False
    has_http = False
    for item in tools:
        if not isinstance(item, dict):
            kept.append(item)
            continue
        tool_id = item.get("id")
        tool_name = item.get("rawName") or item.get("name")
        if tool_id in _REPLACED_IDS or tool_name in _REPLACED_NAMES:
            needs_http = True
            continue
        if tool_id == BUILTIN_OPENAPI_HTTP_TOOL_ID or tool_name == BUILTIN_OPENAPI_HTTP_TOOL_NAME:
            has_http = True
        kept.append(item)
    if needs_http and not has_http:
        kept.append(http_tool_entry())
    return kept


def rewrite_stored_skill_tools() -> int:
    from apps.opspilot.models import LLMSkill

    updated = 0
    for skill in LLMSkill.objects.all().only("id", "tools"):
        rewritten = rewrite_skill_builtin_tools(skill.tools)
        if rewritten != skill.tools:
            skill.tools = rewritten
            skill.save(update_fields=["tools"])
            updated += 1
    return updated
