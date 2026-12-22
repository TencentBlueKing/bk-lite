"""整理模型建议与缓存分析结果，供报告、对比卡和下载文档共用。"""

from apps.opspilot.metis.llm.chain.report_renderers.repair_commands import suggest_fix_command

_SEVERITIES = {
    "critical": "critical",
    "严重": "critical",
    "紧急": "critical",
    "high": "high",
    "高": "high",
    "高危": "high",
    "warning": "warning",
    "警告": "warning",
    "中": "warning",
    "info": "info",
    "提示": "info",
    "低": "info",
    "信息": "info",
}


def _categorize_issue(issue: str) -> str:
    """根据 issue 文本归类"""
    if "资源" in issue or "resource" in issue.lower():
        return "资源配置"
    if "探针" in issue or "probe" in issue.lower() or "健康" in issue:
        return "健康检查"
    if "latest" in issue or "标签" in issue or "镜像" in issue:
        return "镜像管理"
    if "root" in issue or "安全" in issue or "security" in issue.lower():
        return "安全加固"
    if "副本" in issue or "replica" in issue.lower() or "单点" in issue:
        return "可靠性"
    return "配置优化"


def _severity_for_issue(issue: str) -> str:
    """根据 issue 判断严重级别"""
    if "root" in issue or "安全" in issue:
        return "critical"
    if "资源限制" in issue or "单副本" in issue or "单点" in issue:
        return "high"
    if "探针" in issue or "latest" in issue:
        return "warning"
    return "info"


def _cached_items(cache: dict) -> list[dict]:
    items = []
    for deployment in cache.get("deployments") or []:
        name = deployment.get("name", "")
        ns = deployment.get("namespace", "")
        containers = deployment.get("config_analysis", {}).get("containers", [])
        container_issues = [issue for container in containers for issue in container.get("issues", [])]
        for issue in deployment.get("issues", []) + container_issues:
            items.append(
                {
                    "target_name": name,
                    "namespace": ns,
                    "target_type": "Deployment",
                    "category": _categorize_issue(issue),
                    "severity": _severity_for_issue(issue),
                    "summary": issue,
                    "before": "",
                    "after": "",
                    "fix_command": suggest_fix_command(issue, name, ns),
                }
            )
    return items


def _as_dict(item) -> dict:
    if isinstance(item, dict):
        return item
    return item.dict() if hasattr(item, "dict") else item.model_dump()


def _target(item) -> str:
    # 原始模型对象在补全前不作为独立目标计数，标准化后按实际字段统计覆盖。
    if not isinstance(item, dict):
        return "/"
    return f"{item.get('namespace', '')}/{item.get('target_name', '')}"


def _item_key(item: dict) -> str:
    return f"{_target(item)}:{item.get('summary', '')}"


def prepare_repair_items(items: list, cache: dict, expected_target_count: int, target_names: list[str] | None) -> tuple[list[dict], str]:
    """按旧工具约定补全调用方条目，再过滤目标并生成覆盖率提示。"""
    if not items and cache.get("deployments"):
        items = _cached_items(cache) or items
    elif items and expected_target_count > 1 and len({_target(item) for item in items}) < expected_target_count:
        extra = _cached_items(cache)
        if extra:
            # 只与调用方提供的建议去重，同一问题在多个容器上的出现次数保留。
            provided = {_item_key(_as_dict(item)) for item in items}
            for item in extra:
                if _item_key(item) not in provided:
                    items.append(item)

    if target_names:
        selected = {name.lower().strip() for name in target_names}
        items = [item for item in items if (item.get("target_name", "") if isinstance(item, dict) else "").lower().strip() in selected]

    normalized = []
    for item in items:
        data = _as_dict(item)
        data["severity"] = _SEVERITIES.get(data.get("severity", "info").lower().strip(), "warning")
        normalized.append(data)

    actual = len({_target(item) for item in normalized})
    note = ""
    if expected_target_count > 0 and actual < expected_target_count:
        note = f"（注意：本报告覆盖了 {actual}/{expected_target_count} 个有问题的目标）"
    return normalized, note
