"""修复报告里的建议文本。此处仅渲染，不执行命令。"""

import json

_SECURITY_CONTEXT = {"securityContext": {"runAsNonRoot": True, "runAsUser": 1000}}


def _container_change(issue: str) -> dict:
    if "资源限制" in issue:
        return {"resources": {"limits": {"cpu": "500m", "memory": "256Mi"}, "requests": {"cpu": "100m", "memory": "128Mi"}}}
    if "资源请求" in issue:
        return {"resources": {"requests": {"cpu": "100m", "memory": "128Mi"}}}
    if "存活探针" in issue:
        return {"livenessProbe": {"httpGet": {"path": "/healthz", "port": 8080}, "initialDelaySeconds": 30, "periodSeconds": 10}}
    if "就绪探针" in issue:
        return {"readinessProbe": {"httpGet": {"path": "/ready", "port": 8080}, "initialDelaySeconds": 5, "periodSeconds": 5}}
    return {}


def _compact(data: dict) -> str:
    return json.dumps(data, separators=(",", ":"))


def suggest_fix_command(issue: str, name: str, ns: str) -> str:
    change = _container_change(issue)
    if change:
        pod_spec = {"containers": [{"name": name, **change}]}
    elif "latest" in issue:
        return f"# 请手动更新镜像标签为具体版本\nkubectl set image deployment/{name} -n {ns} {name}=<image>:<specific-tag>"
    elif "root" in issue or "安全" in issue:
        pod_spec = _SECURITY_CONTEXT
    elif "单副本" in issue or "单点" in issue:
        return f"kubectl scale deployment {name} -n {ns} --replicas=3"
    else:
        return f"# {issue}\n# 请根据实际情况手动修复"
    patch = _compact({"spec": {"template": {"spec": pod_spec}}})
    return f"kubectl patch deployment {name} -n {ns} --type=strategic -p '{patch}'"


def _batch_patch(issue: str) -> str:
    """批量卡保留原有 JSON 换行和缩进，仅渲染固定字段。"""
    change = _container_change(issue)
    if change:
        fields = _compact(change)[1:-1]
        fields = fields.replace(',"requests":', ',\n               "requests":').replace(',"initialDelaySeconds":', ',\n      "initialDelaySeconds":')
        body = '"containers":[{\n    "name":"$dep",\n    ' + fields + "\n  }]"
    elif "root" in issue or "安全" in issue:
        body = "\n    " + _compact(_SECURITY_CONTEXT)[1:-1] + "\n  "
    else:
        return "{}"
    return '{\n  "spec":{"template":{"spec":{' + body + "}}}\n}"


def _batch_commands(summary, commands):
    namespaces = {ns for _, ns, _ in commands}
    if len(namespaces) != 1:
        lines = [f'kubectl patch deployment {name} -n {ns} \\\n  --type=strategic -p "$PATCH"' for name, ns, _ in commands]
        return f"PATCH='{_batch_patch(summary)}'\n\n" + "\n".join(lines)

    ns = namespaces.pop()
    names = [name for name, _, _ in commands]
    sample = commands[0][2]
    loop = f"for dep in {' '.join(names)}; do\n"
    if "kubectl scale" in sample:
        return loop + f"  kubectl scale deployment $dep -n {ns} --replicas=3\ndone"
    if "kubectl set image" in sample or "手动更新" in sample:
        return (
            f"# 请为以下工作负载更新镜像标签：\n# {', '.join(names)}\n# 示例：kubectl set image deployment/<name> -n {ns} <container>=<image>:<tag>"
        )
    return f"PATCH='{_batch_patch(summary)}'\n\n{loop}" + f'  kubectl patch deployment $dep -n {ns} \\\n    --type=strategic -p "$PATCH"\ndone'


def render_repair_commands(items: list[dict]) -> str:
    """同一问题合并成一张卡，沿用对比视图和下载文档中的条目顺序。"""
    groups = {}
    for item in items:
        command = item.get("fix_command", "")
        if command:
            groups.setdefault(item.get("summary", ""), []).append((item.get("target_name", ""), item.get("namespace", ""), command))

    parts = []
    for summary, commands in groups.items():
        if len(commands) == 1:
            name, ns, body = commands[0]
            label = f"{ns}/{name}"
        else:
            label = f"{len(commands)} 个工作负载"
            body = _batch_commands(summary, commands)
        parts.append(f"**{summary}** ({label})\n```bash\n{body}\n```")
    return "\n\n".join(parts)
