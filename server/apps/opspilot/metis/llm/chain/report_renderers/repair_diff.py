"""把已规范化的修复项按卡片展示方式分组，保留下载文档和命令卡片使用的顺序。"""

from itertools import groupby

from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

_SEVERITY_ORDER = {"critical": 0, "high": 1, "warning": 2, "info": 3}
_SEVERITY_LABELS = {"critical": "严重", "high": "高危", "warning": "中危", "info": "低危"}


def _example_pair(issue: str) -> tuple[str, str]:
    if "资源限制" in issue or "未设置资源限制" in issue:
        return "resources: {}  # 未设置限制", "resources:\n  limits:\n    cpu: 500m\n    memory: 256Mi\n  requests:\n    cpu: 100m\n    memory: 128Mi"
    if "资源请求" in issue or "未设置资源请求" in issue:
        return "resources: {}  # 未设置请求", "resources:\n  requests:\n    cpu: 100m\n    memory: 128Mi"
    if "存活探针" in issue:
        return (
            "livenessProbe: null  # 未配置",
            "livenessProbe:\n  httpGet:\n    path: /healthz\n    port: 8080\n  initialDelaySeconds: 30\n  periodSeconds: 10",
        )
    if "就绪探针" in issue:
        return (
            "readinessProbe: null  # 未配置",
            "readinessProbe:\n  httpGet:\n    path: /ready\n    port: 8080\n  initialDelaySeconds: 5\n  periodSeconds: 5",
        )
    if "latest" in issue:
        return "image: xxx:latest  # 使用了 latest 标签", "image: xxx:1.25.3  # 使用明确版本标签"
    if "root" in issue:
        return "securityContext: {}  # 未限制运行用户", "securityContext:\n  runAsNonRoot: true\n  runAsUser: 1000"
    if "单副本" in issue or "单点" in issue:
        return "replicas: 1  # 单副本", "replicas: 3  # 多副本高可用"
    return "# (当前配置存在问题)", "# (建议修复)"


def _item_label(item, mode):
    namespace = item.get("namespace", "")
    name = item.get("target_name", "")
    kind = item.get("target_type", "")
    summary = item.get("summary", "")
    if mode == "target":
        return f"# {summary}"
    if mode == "scope":
        return f"# {name} ({kind})".rstrip(" ()")
    if mode == "severity":
        return f"# {namespace}/{name}".replace("#/", "# ")
    if mode == "category":
        label = f"# {namespace}/{name}".rstrip("/")
        return f"{label} ({kind})" if kind else label
    return f"# {namespace}/{name} - {summary}".replace("/ - ", " - ").replace("/- ", "- ")


def _diff_pair(item, mode):
    label = _item_label(item, mode)
    before = item.get("before", "").strip()
    after = item.get("after", "").strip()
    # 空间和风险视图按缺失侧补示例，其余视图只在两侧均为空时补示例。
    if mode not in ("severity", "scope") and (before or after):
        before = before or "# (当前配置)"
        after = after or "# (建议配置)"
    elif not before or not after:
        original, suggestion = _example_pair(item.get("summary", ""))
        before = before or original
        after = after or suggestion
    return f"{label}\n{before}", f"{label}\n{after}"


def _position(item):
    return item.get("namespace", ""), item.get("target_name", "")


def _risk(item):
    return _SEVERITY_ORDER.get(item.get("severity"), 9)


def _ordered_groups(items, mode):
    if mode == "target":
        # 同名对象按原输入顺序展示，类型只参与相邻分组。
        items.sort(key=_position)
        return groupby(items, key=lambda row: (*_position(row), row.get("target_type", "")))
    if mode == "scope":
        items.sort(key=_position)
        return groupby(items, key=lambda row: row.get("namespace", ""))
    if mode == "severity":
        items.sort(key=lambda row: (_risk(row), *_position(row)))
        return groupby(items, key=lambda row: row["severity"])
    if mode == "category":
        items.sort(key=lambda row: (_risk(row), row.get("category", "")))
        return groupby(items, key=lambda row: (row.get("category", ""), row["severity"]))
    items.sort(key=lambda row: (*_position(row), _risk(row)))
    return [(None, items)]


def _group_header(mode, key, rows):
    if mode == "target":
        namespace, name, kind = key
        return name, kind, namespace, " | ".join(row.get("summary", "") for row in rows)
    if mode == "category":
        category, _ = key
        names = ", ".join(row.get("target_name", "") for row in rows)
        return names, "Multiple", "-", f"{category or '修复项'}（{len(rows)} 个目标）"

    if mode == "scope":
        title, kind, namespace = key or "未指定空间", "Scope", key or "-"
    elif mode == "severity":
        title, kind, namespace = _SEVERITY_LABELS.get(key, key), "Severity", "-"
    else:
        title, kind, namespace = "全部", "All", "-"
    categories = {row.get("category") or row.get("summary", "") for row in rows}
    summary = f"共 {len(rows)} 项修复：{' | '.join(sorted(categories))}"
    return f"{title}（{count_distinct_repair_targets(rows)} 个目标）", kind, namespace, summary


def build_repair_diff_items(items: list[dict], mode: str) -> list[dict]:
    """原地排列修复项，供后续命令卡和 DOCX 使用。"""
    result = []
    for key, group in _ordered_groups(items, mode):
        rows = list(group)
        pairs = [_diff_pair(row, mode) for row in rows]
        name, kind, namespace, summary = _group_header(mode, key, rows)
        result.append(
            {
                "workload_name": name,
                "workload_type": kind,
                "namespace": namespace,
                "severity": min(rows, key=_risk)["severity"],
                "summary": summary,
                "before_yaml": "\n\n".join(before for before, _ in pairs),
                "after_yaml": "\n\n".join(after for _, after in pairs),
            }
        )
    return result
