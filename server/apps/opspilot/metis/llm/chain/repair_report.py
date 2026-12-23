import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, List, Optional

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from pydantic import BaseModel as PydanticBaseModel
from pydantic import Field as PydanticField

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.chain.k8s_report_tools import (
    RENDERER_REGISTRY,
    build_repair_mode_choice_args,
    find_pending_k8s_analysis_choice,
    get_renderer,
)
from apps.opspilot.services.tool_policies.terminal_user_choice import finalize_user_choice
from apps.opspilot.utils.pending_question import KIND_K8S_REPAIR_MODE, allows_user_questions, take_k8s_analysis_details


class RepairReportTools:
    def _enabled_report_capabilities(self) -> set[str]:
        """已启用的 report 类 capability 集合(由 skill 包声明 ∩ 渲染器注册表)。

        任何 report 能力的判断都从这里走,避免在多处硬编码 capability 名。
        """
        return set(RENDERER_REGISTRY.keys()) & getattr(self, "_skill_package_capabilities", set())

    def _has_report_capability(self, capability: str) -> bool:
        return capability in self._enabled_report_capabilities()

    def _enable_config_analysis_report(self) -> bool:
        return self._has_report_capability("config_analysis_report")

    def _enable_repair_diff_report(self) -> bool:
        return self._has_report_capability("repair_diff_report")

    def _stable_report_id(self, capability: str, config: RunnableConfig = None) -> Optional[str]:
        """同一执行内复用报告 ID，避免重复追加相同卡片。"""
        configurable = config.get("configurable", {}) if isinstance(config, dict) else {}
        execution_id = configurable.get("execution_id") if isinstance(configurable, dict) else None
        if not execution_id:
            execution_id = getattr(getattr(self, "_extra_config", None), "execution_id", None)
        return f"{capability}_{execution_id}" if execution_id else None

    async def _aemit_report_event(
        self,
        capability: str,
        parsed: Any,
        config: RunnableConfig,
    ) -> Optional[str]:
        """在异步 Runnable 工具内部派发报告事件，保留父 run 上下文。"""
        if not self._has_report_capability(capability):
            return None
        renderer = get_renderer(capability)
        if renderer is None:
            return None
        ec = getattr(self, "_extra_config", None)
        matched = list(getattr(ec, "matched_skill_packages", None) or []) if ec else []
        payload = renderer(parsed, matched[0] if matched else {})
        if not payload:
            return None
        stable_report_id = self._stable_report_id(capability, config)
        if stable_report_id:
            payload["report_id"] = stable_report_id

        await config["configurable"]["pi_emit"](capability, payload)
        return payload.get("report_id")

    @staticmethod
    def _normalize_repair_group_by(group_by: str) -> str:
        value = str(group_by or "").strip().lower()
        if value in {"category", "target", "scope", "severity", "all"}:
            return value
        if value == "namespace" or "空间" in value or "namespace" in value or "schema" in value:
            return "scope"
        if "等级" in value or "severity" in value or "高危" in value or "风险" in value:
            return "severity"
        if "工作负载" in value or "目标" in value or "target" in value:
            return "target"
        if "类别" in value or "问题" in value or "category" in value:
            return "category"
        if "全部" in value or "一次性" in value or "直接展示" in value or "single" in value or "all" in value:
            return "all"
        return "target"

    def _build_bulk_repair_tool(self, _analysis_cache: dict = None):  # noqa: C901
        """构建通用修复报告工具：LLM 生成内容，代码只负责聚合与渲染，不限定领域"""

        if _analysis_cache is None:
            _analysis_cache = {}

        class RepairItem(PydanticBaseModel):
            target_name: str = PydanticField(description="修复目标名称（如工作负载名、数据库表名、服务名）")
            namespace: str = PydanticField(default="", description="所属空间（如 K8s namespace）")
            target_type: str = PydanticField(default="", description="目标类型（如 Deployment、Table）")
            category: str = PydanticField(default="", description="问题类别（如 '资源配置'、'安全加固'）")
            severity: str = PydanticField(default="high", description="严重程度：critical/high/warning/info")
            summary: str = PydanticField(description="问题简述（必填，如'未配置资源限制'）")
            before: str = PydanticField(default="", description="当前有问题的配置（1-3行关键配置，如 'resources: {}'）")
            after: str = PydanticField(default="", description="修复后的配置（1-3行，如 'resources:\\n  limits:\\n    cpu: 500m'）")
            fix_command: str = PydanticField(default="", description="修复命令（如 kubectl patch deploy/x -n ns --type=strategic -p '{...}'）")

        class BulkRepairInput(PydanticBaseModel):
            title: str = PydanticField(default="K8S 配置修复对比", description="报告标题（如 'K8S 配置修复对比'、'MySQL 索引优化建议'）")
            context_name: str = PydanticField(default="", description="上下文名称（如集群名、数据库实例名）")
            items: List[RepairItem] = PydanticField(default=[], description="修复项列表（可选：留空则自动从分析结果生成）")
            target_names: List[str] = PydanticField(
                default=[],
                description="要包含的目标名称过滤列表（如 ['payment-gateway']）。留空=全部。当检查特定工作负载时必须填写，自动生成时会只保留这些目标。",
            )
            expected_target_count: int = PydanticField(default=0, description="预期的修复目标数量（即分析报告中有问题的目标总数）。用于校验是否遗漏，必须填写真实数量。")
            group_by: str = PydanticField(
                default="target",
                description=(
                    "报告组织方式：\n" "- 'scope': 按所属空间聚合\n" "- 'severity': 按风险等级聚合\n" "- 'all': 全部合并为一条\n" "兼容旧值：'target' 按目标聚合，'category' 按问题类别聚合"
                ),
            )

        async def _generate_repair_report(
            title: str,
            context_name: str,
            items: List[dict],
            group_by: str = "target",
            expected_target_count: int = 0,
            target_names: List[str] = None,
            config: RunnableConfig = None,
        ) -> str:
            import uuid
            from itertools import groupby as _groupby

            group_by = self._normalize_repair_group_by(group_by)

            # ========== 自动补全：如果 LLM 没传 items 或 items 不完整，从分析缓存生成 ==========
            def _auto_generate_items_from_cache() -> List[dict]:
                """从分析结果缓存中自动生成修复项"""
                cached = _analysis_cache.get("deployments", [])
                if not cached:
                    return []
                auto_items = []
                for dep in cached:
                    dep_name = dep.get("name", "")
                    dep_ns = dep.get("namespace", "")
                    issues = dep.get("issues", [])
                    config_analysis = dep.get("config_analysis", {})
                    containers = config_analysis.get("containers", [])

                    # 收集容器级别的 issues
                    container_issues = []
                    for c in containers:
                        container_issues.extend(c.get("issues", []))

                    all_issues = issues + container_issues
                    if not all_issues:
                        continue

                    # 为每个 issue 生成一个 repair item
                    for issue in all_issues:
                        category = _categorize_issue(issue)
                        severity = _severity_for_issue(issue)
                        fix_cmd = _fix_command_for_issue(issue, dep_name, dep_ns)
                        auto_items.append(
                            {
                                "target_name": dep_name,
                                "namespace": dep_ns,
                                "target_type": "Deployment",
                                "category": category,
                                "severity": severity,
                                "summary": issue,
                                "before": "",
                                "after": "",
                                "fix_command": fix_cmd,
                            }
                        )
                return auto_items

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

            def _fix_command_for_issue(issue: str, name: str, ns: str) -> str:
                """根据 issue 生成修复命令"""
                base = f"kubectl patch deployment {name} -n {ns} --type=strategic"

                def _build_patch_command(patch: dict) -> str:
                    return f"{base} -p '{json.dumps(patch, separators=(',', ':'))}'"

                if "资源限制" in issue or "未设置资源限制" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "resources": {
                                                    "limits": {"cpu": "500m", "memory": "256Mi"},
                                                    "requests": {"cpu": "100m", "memory": "128Mi"},
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {"spec": {"containers": [{"name": name, "resources": {"requests": {"cpu": "100m", "memory": "128Mi"}}}]}}
                            }
                        }
                    )
                if "存活探针" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "livenessProbe": {
                                                    "httpGet": {"path": "/healthz", "port": 8080},
                                                    "initialDelaySeconds": 30,
                                                    "periodSeconds": 10,
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "就绪探针" in issue:
                    return _build_patch_command(
                        {
                            "spec": {
                                "template": {
                                    "spec": {
                                        "containers": [
                                            {
                                                "name": name,
                                                "readinessProbe": {
                                                    "httpGet": {"path": "/ready", "port": 8080},
                                                    "initialDelaySeconds": 5,
                                                    "periodSeconds": 5,
                                                },
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    )
                if "latest" in issue:
                    return f"# 请手动更新镜像标签为具体版本\nkubectl set image deployment/{name} -n {ns} {name}=<image>:<specific-tag>"
                if "root" in issue or "安全" in issue:
                    return f'{base} -p \'{{"spec":{{"template":{{"spec":{{"securityContext":{{"runAsNonRoot":true,"runAsUser":1000}}}}}}}}}}\''
                if "单副本" in issue or "单点" in issue:
                    return f"kubectl scale deployment {name} -n {ns} --replicas=3"
                return f"# {issue}\n# 请根据实际情况手动修复"

            # ========== 合并逻辑：LLM 传的 items + 自动补全 ==========
            # 自动生成后由 target_names 过滤保证范围，不再用 expected_target_count 禁止自动生成
            if not items and _analysis_cache.get("deployments"):
                # items 为空，从缓存自动生成
                auto_items = _auto_generate_items_from_cache()
                if auto_items:
                    items = auto_items
                # 自动填充 context_name
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]
            elif items and expected_target_count > 1:
                # items 非空但不完整（多目标场景且数量不足），尝试补充
                actual_in_items = {
                    f"{it.get('namespace', '') if isinstance(it, dict) else ''}/{it.get('target_name', '') if isinstance(it, dict) else ''}"
                    for it in items
                }
                if len(actual_in_items) < expected_target_count:
                    auto_items = _auto_generate_items_from_cache()
                    if auto_items:
                        existing_keys = set()
                        for it in items:
                            d = it if isinstance(it, dict) else (it.dict() if hasattr(it, "dict") else it.model_dump())
                            existing_keys.add(f"{d.get('namespace', '')}/{d.get('target_name', '')}:{d.get('summary', '')}")
                        for ai in auto_items:
                            key = f"{ai['namespace']}/{ai['target_name']}:{ai['summary']}"
                            if key not in existing_keys:
                                items.append(ai)
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]
            else:
                # items 已提供 — 保持原样，仅填充 context_name
                if not context_name and _analysis_cache.get("cluster_name"):
                    context_name = _analysis_cache["cluster_name"]

            # ========== target_names 过滤：只保留指定目标的 items ==========
            if target_names:
                _target_set = {n.lower().strip() for n in target_names}
                items = [it for it in items if (it.get("target_name", "") if isinstance(it, dict) else "").lower().strip() in _target_set]

            # 标准化 severity（容忍中文、大小写差异）
            _severity_map = {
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

            raw_items = []
            for item in items:
                if isinstance(item, dict):
                    d = item
                else:
                    d = item.dict() if hasattr(item, "dict") else item.model_dump()
                # 标准化 severity
                raw_sev = d.get("severity", "info").lower().strip()
                d["severity"] = _severity_map.get(raw_sev, "warning")
                raw_items.append(d)

            # 软校验：记录覆盖率，但不阻断生成
            actual_targets = {f"{it.get('namespace', '')}/{it.get('target_name', '')}" for it in raw_items}
            _coverage_note = ""
            if expected_target_count > 0 and len(actual_targets) < expected_target_count:
                _coverage_note = f"（注意：本报告覆盖了 {len(actual_targets)}/{expected_target_count} 个有问题的目标）"

            if not raw_items:
                return "未提供任何修复项。"

            _severity_order = {"critical": 0, "high": 1, "warning": 2, "info": 3}

            def _extract_patch_body(fix_command: str) -> str:
                """从 kubectl patch 命令中提取 -p 后的 JSON 并转为可读 YAML"""
                if not fix_command:
                    return ""
                import re as _cmd_re

                # 用同类引号匹配：-p '...' (贪婪，因为 JSON 内无单引号)
                m = _cmd_re.search(r"""(?:-p|--patch)\s+'([^']+)'""", fix_command)
                if not m:
                    m = _cmd_re.search(r'''(?:-p|--patch)\s+"([^"]+)"''', fix_command)
                if not m:
                    return ""
                json_str = m.group(1).strip()
                try:
                    import json as _pj

                    obj = _pj.loads(json_str)
                    return _json_to_yaml(obj, indent=0)
                except Exception:
                    return json_str[:200]

            def _json_to_yaml(obj, indent=0) -> str:
                """将 JSON 对象转为简洁的 YAML 风格文本（仅展示叶子节点的关键配置）"""
                lines = []
                prefix = "  " * indent
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(v, (dict, list)):
                            lines.append(f"{prefix}{k}:")
                            lines.append(_json_to_yaml(v, indent + 1))
                        else:
                            lines.append(f"{prefix}{k}: {v}")
                elif isinstance(obj, list):
                    for item in obj:
                        if isinstance(item, dict):
                            lines.append(f"{prefix}-")
                            lines.append(_json_to_yaml(item, indent + 1))
                        else:
                            lines.append(f"{prefix}- {item}")
                else:
                    lines.append(f"{prefix}{obj}")
                return "\n".join(lines)

            def _before_snippet_for_issue(issue: str) -> str:
                """根据 issue 类型生成有意义的 before 配置片段"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return "resources: {}  # 未设置限制"
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return "resources: {}  # 未设置请求"
                if "存活探针" in issue:
                    return "livenessProbe: null  # 未配置"
                if "就绪探针" in issue:
                    return "readinessProbe: null  # 未配置"
                if "latest" in issue:
                    return "image: xxx:latest  # 使用了 latest 标签"
                if "root" in issue:
                    return "securityContext: {}  # 未限制运行用户"
                if "单副本" in issue or "单点" in issue:
                    return "replicas: 1  # 单副本"
                return "# (当前配置存在问题)"

            def _after_snippet_for_issue(issue: str) -> str:
                """根据 issue 类型生成有意义的 after 配置片段"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return "resources:\n  limits:\n    cpu: 500m\n    memory: 256Mi\n  requests:\n    cpu: 100m\n    memory: 128Mi"
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return "resources:\n  requests:\n    cpu: 100m\n    memory: 128Mi"
                if "存活探针" in issue:
                    return "livenessProbe:\n  httpGet:\n    path: /healthz\n    port: 8080\n  initialDelaySeconds: 30\n  periodSeconds: 10"
                if "就绪探针" in issue:
                    return "readinessProbe:\n  httpGet:\n    path: /ready\n    port: 8080\n  initialDelaySeconds: 5\n  periodSeconds: 5"
                if "latest" in issue:
                    return "image: xxx:1.25.3  # 使用明确版本标签"
                if "root" in issue:
                    return "securityContext:\n  runAsNonRoot: true\n  runAsUser: 1000"
                if "单副本" in issue or "单点" in issue:
                    return "replicas: 3  # 多副本高可用"
                return "# (建议修复)"

            def _build_diff_pair(summary_text: str, before_val: str, after_val: str, fix_command: str):
                """构建一对 before/after 文本"""
                if before_val or after_val:
                    return (
                        f"# {summary_text}\n{before_val or '# (当前配置)'}",
                        f"# {summary_text}\n{after_val or '# (建议配置)'}",
                    )
                # 根据 issue 类型生成有意义的 before/after 片段
                before_snippet = _before_snippet_for_issue(summary_text)
                after_snippet = _after_snippet_for_issue(summary_text)
                return (
                    f"# {summary_text}\n{before_snippet}",
                    f"# {summary_text}\n{after_snippet}",
                )

            diff_items = []

            if group_by == "target":
                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", "")))
                for key, group in _groupby(raw_items, key=lambda x: (x.get("namespace", ""), x.get("target_name", ""), x.get("target_type", ""))):
                    group_list = list(group)
                    ns, name, ttype = key
                    before_parts = []
                    after_parts = []
                    summaries = []
                    worst_severity = "info"
                    for it in group_list:
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        fix_cmd = it.get("fix_command", "")
                        b_text, a_text = _build_diff_pair(summary_text, before_val, after_val, fix_cmd)
                        before_parts.append(b_text)
                        after_parts.append(a_text)
                        summaries.append(summary_text)
                        if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                            worst_severity = it.get("severity", "info")
                    diff_items.append(
                        {
                            "workload_name": name,
                            "workload_type": ttype,
                            "namespace": ns,
                            "severity": worst_severity,
                            "summary": " | ".join(summaries),
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "scope":
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", "")))
                for namespace, group in _groupby(raw_items, key=lambda x: x.get("namespace", "")):
                    group_list = list(group)
                    before_parts = []
                    after_parts = []
                    categories = set()
                    worst_severity = "info"
                    for it in group_list:
                        label = f"# {it.get('target_name', '')} ({it.get('target_type', '')})".rstrip(" ()")
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        before_parts.append(f"{label}\n{before_val or _before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{after_val or _after_snippet_for_issue(summary_text)}")
                        categories.add(it.get("category", "") or summary_text)
                        if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                            worst_severity = it.get("severity", "info")
                    target_count = count_distinct_repair_targets(group_list)
                    display_namespace = namespace or "未指定空间"
                    diff_items.append(
                        {
                            "workload_name": f"{display_namespace}（{target_count} 个目标）",
                            "workload_type": "Scope",
                            "namespace": namespace or "-",
                            "severity": worst_severity,
                            "summary": f"共 {len(group_list)} 项修复：{' | '.join(sorted(categories))}",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "severity":
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                severity_labels = {"critical": "严重", "high": "高危", "warning": "中危", "info": "低危"}
                raw_items.sort(key=lambda x: (_severity_order.get(x.get("severity"), 9), x.get("namespace", ""), x.get("target_name", "")))
                for severity, group in _groupby(raw_items, key=lambda x: x.get("severity", "info")):
                    group_list = list(group)
                    before_parts = []
                    after_parts = []
                    categories = set()
                    for it in group_list:
                        label = f"# {it.get('namespace', '')}/{it.get('target_name', '')}".replace("#/", "# ")
                        summary_text = it.get("summary", "")
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        before_parts.append(f"{label}\n{before_val or _before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{after_val or _after_snippet_for_issue(summary_text)}")
                        categories.add(it.get("category", "") or summary_text)
                    target_count = count_distinct_repair_targets(group_list)
                    diff_items.append(
                        {
                            "workload_name": f"{severity_labels.get(severity, severity)}（{target_count} 个目标）",
                            "workload_type": "Severity",
                            "namespace": "-",
                            "severity": severity,
                            "summary": f"共 {len(group_list)} 项修复：{' | '.join(sorted(categories))}",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            elif group_by == "category":
                raw_items.sort(key=lambda x: (_severity_order.get(x.get("severity"), 9), x.get("category", "")))
                for key, group in _groupby(raw_items, key=lambda x: (x.get("category", ""), x.get("severity", "info"))):
                    group_list = list(group)
                    category, severity = key
                    before_parts = []
                    after_parts = []
                    target_names = []
                    for it in group_list:
                        label = f"# {it.get('namespace', '')}/{it.get('target_name', '')}".rstrip("/")
                        if it.get("target_type"):
                            label += f" ({it['target_type']})"
                        before_val = it.get("before", "").strip()
                        after_val = it.get("after", "").strip()
                        summary_text = it.get("summary", "")
                        if before_val or after_val:
                            before_parts.append(f"{label}\n{before_val or '# (当前配置)'}")
                            after_parts.append(f"{label}\n{after_val or '# (建议配置)'}")
                        else:
                            before_parts.append(f"{label}\n{_before_snippet_for_issue(summary_text)}")
                            after_parts.append(f"{label}\n{_after_snippet_for_issue(summary_text)}")
                        target_names.append(it.get("target_name", ""))
                    diff_items.append(
                        {
                            "workload_name": ", ".join(target_names),
                            "workload_type": "Multiple",
                            "namespace": "-",
                            "severity": severity,
                            "summary": f"{category}（{len(group_list)} 个目标）" if category else f"修复项（{len(group_list)} 个目标）",
                            "before_yaml": "\n\n".join(before_parts),
                            "after_yaml": "\n\n".join(after_parts),
                        }
                    )

            else:
                before_parts = []
                after_parts = []
                categories = set()
                worst_severity = "info"
                raw_items.sort(key=lambda x: (x.get("namespace", ""), x.get("target_name", ""), _severity_order.get(x.get("severity"), 9)))
                for it in raw_items:
                    label = f"# {it.get('namespace', '')}/{it.get('target_name', '')} - {it.get('summary', '')}".replace("/ - ", " - ").replace(
                        "/- ", "- "
                    )
                    before_val = it.get("before", "").strip()
                    after_val = it.get("after", "").strip()
                    summary_text = it.get("summary", "")
                    if before_val or after_val:
                        before_parts.append(f"{label}\n{before_val or '# (当前配置)'}")
                        after_parts.append(f"{label}\n{after_val or '# (建议配置)'}")
                    else:
                        before_parts.append(f"{label}\n{_before_snippet_for_issue(summary_text)}")
                        after_parts.append(f"{label}\n{_after_snippet_for_issue(summary_text)}")
                    categories.add(it.get("category", "") or summary_text)
                    if _severity_order.get(it.get("severity"), 9) < _severity_order.get(worst_severity, 9):
                        worst_severity = it.get("severity", "info")
                from apps.opspilot.metis.llm.chain.repair_report_identity import count_distinct_repair_targets

                target_count = count_distinct_repair_targets(raw_items)
                diff_items.append(
                    {
                        "workload_name": f"全部（{target_count} 个目标）",
                        "workload_type": "All",
                        "namespace": "-",
                        "severity": worst_severity,
                        "summary": f"共 {len(raw_items)} 项修复：{' | '.join(sorted(categories))}",
                        "before_yaml": "\n\n".join(before_parts),
                        "after_yaml": "\n\n".join(after_parts),
                    }
                )

            def _get_patch_json_for_issue(issue: str) -> str:
                """根据 issue 类型返回紧凑的 patch JSON（多行格式，便于阅读）"""
                if "资源限制" in issue or "未设置资源限制" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "resources":{"limits":{"cpu":"500m","memory":"256Mi"},\n'
                        '               "requests":{"cpu":"100m","memory":"128Mi"}}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "资源请求" in issue or "未设置资源请求" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "resources":{"requests":{"cpu":"100m","memory":"128Mi"}}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "存活探针" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "livenessProbe":{"httpGet":{"path":"/healthz","port":8080},\n'
                        '      "initialDelaySeconds":30,"periodSeconds":10}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "就绪探针" in issue:
                    return (
                        "{\n"
                        '  "spec":{"template":{"spec":{"containers":[{\n'
                        '    "name":"$dep",\n'
                        '    "readinessProbe":{"httpGet":{"path":"/ready","port":8080},\n'
                        '      "initialDelaySeconds":5,"periodSeconds":5}\n'
                        "  }]}}}\n"
                        "}"
                    )
                if "root" in issue or "安全" in issue:
                    return '{\n  "spec":{"template":{"spec":{\n    "securityContext":{"runAsNonRoot":true,"runAsUser":1000}\n  }}}\n}'
                return "{}"

            # 收集修复命令（按问题类型分组生成批量命令，避免 LLM 输出 token 超限）
            commands_by_issue: dict = {}  # issue_summary -> [(name, ns, cmd)]
            for it in raw_items:
                fix_cmd = it.get("fix_command", "")
                if not fix_cmd:
                    continue
                summary = it.get("summary", "")
                name = it.get("target_name", "")
                ns = it.get("namespace", "")
                commands_by_issue.setdefault(summary, []).append((name, ns, fix_cmd))

            commands_text = ""
            if commands_by_issue:
                commands_text_parts = []
                for issue_summary, cmd_list in commands_by_issue.items():
                    if len(cmd_list) == 1:
                        name, ns, cmd = cmd_list[0]
                        commands_text_parts.append(f"**{issue_summary}** ({ns}/{name})\n```bash\n{cmd}\n```")
                    else:
                        # 批量格式：如果命令模式相同（只是名字不同），用 for 循环
                        namespaces = {ns for _, ns, _ in cmd_list}
                        names = [name for name, _, _ in cmd_list]
                        if len(namespaces) == 1:
                            ns = namespaces.pop()
                            # 检查是否可用 scale 命令（简短）
                            sample_cmd = cmd_list[0][2]
                            if "kubectl scale" in sample_cmd:
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\nfor dep in {' '.join(names)}; do\n"
                                    f"  kubectl scale deployment $dep -n {ns} --replicas=3\n"
                                    f"done\n```"
                                )
                            elif "kubectl set image" in sample_cmd or "手动更新" in sample_cmd:
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\n# 请为以下工作负载更新镜像标签：\n"
                                    f"# {', '.join(names)}\n"
                                    f"# 示例：kubectl set image deployment/<name> -n {ns} <container>=<image>:<tag>\n```"
                                )
                            else:
                                # 用 PATCH 变量 + for 循环，避免超长单行
                                patch_json = _get_patch_json_for_issue(issue_summary)
                                commands_text_parts.append(
                                    f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                    f"```bash\n"
                                    f"PATCH='{patch_json}'\n\n"
                                    f"for dep in {' '.join(names)}; do\n"
                                    f"  kubectl patch deployment $dep -n {ns} \\\n"
                                    f'    --type=strategic -p "$PATCH"\n'
                                    f"done\n```"
                                )
                        else:
                            # 多个 namespace，用 PATCH 变量 + 逐条列出
                            patch_json = _get_patch_json_for_issue(issue_summary)
                            cmds_short = [f'kubectl patch deployment {n} -n {ns} \\\n  --type=strategic -p "$PATCH"' for n, ns, _ in cmd_list]
                            commands_text_parts.append(
                                f"**{issue_summary}** ({len(cmd_list)} 个工作负载)\n"
                                f"```bash\n"
                                f"PATCH='{patch_json}'\n\n" + "\n".join(cmds_short) + "\n```"
                            )
                commands_text = "\n\n".join(commands_text_parts)

            # dispatch 修复命令事件（直接渲染到前端，不经过 LLM 输出）
            if commands_text:
                try:
                    await config["configurable"]["pi_emit"](
                        "repair_commands",
                        {
                            "commands_id": str(uuid.uuid4())[:8],
                            "commands_markdown": commands_text,
                        },
                    )
                except Exception as e:
                    logger.warning("event=pi_repair_commands_failed failed_stage=dispatch error_type=%s", type(e).__name__)

            # 修复对比与 repair_commands / docx 同路 await 派发（避免后处理丢事件），
            # 但仍受 repair_diff_report capability 门禁约束：未声明能力时不推对比卡。
            emitted_diff_capability = None
            if diff_items:
                if not self._enable_repair_diff_report():
                    logger.warning(
                        "skip repair_diff_report: capability not enabled (items=%s)",
                        len(diff_items),
                    )
                else:
                    try:
                        from apps.opspilot.metis.llm.chain.report_renderers.k8s import render_repair_diff_report

                        diff_payload = render_repair_diff_report(
                            {
                                "title": title,
                                "cluster_name": context_name,
                                "items": diff_items,
                            },
                            {},
                        )
                        if diff_payload:
                            stable_report_id = self._stable_report_id("repair_diff_report", config)
                            if stable_report_id:
                                diff_payload["report_id"] = stable_report_id
                            await config["configurable"]["pi_emit"]("repair_diff_report", diff_payload)
                            emitted_diff_capability = "repair_diff_report"
                            logger.debug(
                                "dispatched repair_diff_report report_id=%s items=%s",
                                diff_payload.get("report_id"),
                                len(diff_items),
                            )
                        else:
                            logger.warning(
                                "repair_diff_report renderer returned empty payload; items=%s",
                                len(diff_items),
                            )
                    except Exception as e:
                        logger.warning("event=pi_repair_report_failed failed_stage=dispatch error_type=%s", type(e).__name__)

            # 生成 .docx 报告并 dispatch 下载事件
            try:
                from apps.opspilot.metis.llm.tools.kubernetes.report_generator import generate_k8s_report_docx
                from apps.opspilot.services.generated_file_delivery_service import build_generated_file_download_event

                report_data_for_docx = {
                    "cluster_name": context_name,
                    "raw_items": raw_items,
                }
                # DOCX 是双 capability 修复闭环的正式产物，不能因机器负载或
                # 报告条目较多超过固定 5 秒就静默丢弃。生成过程不依赖外部
                # 服务，放在线程中等待完成即可，且不会阻塞事件循环。
                docx_bytes = await asyncio.to_thread(generate_k8s_report_docx, report_data_for_docx)
                filename = f"K8S配置检查报告_{context_name}_{datetime.now().strftime('%Y%m%d')}.docx"
                download_event = build_generated_file_download_event(
                    filename=filename,
                    content_bytes=docx_bytes,
                    mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
                await config["configurable"]["pi_emit"]("report_file_download", download_event)
            except Exception as e:
                logger.warning("event=pi_repair_report_failed failed_stage=docx error_type=%s", type(e).__name__)

            result_parts = [f"已生成修复对比报告，共 {len(raw_items)} 项修复。{_coverage_note}"]
            if commands_text:
                result_parts.append("\n\n修复命令已直接展示给用户（通过界面卡片），你不需要再重复输出命令。" "\n只需简短告知用户：修复命令已在上方展示，请根据实际情况调整后执行。")
            else:
                result_parts.append("\n\n修复建议已在对比报告中展示。")

            payload = {
                "message": "".join(result_parts),
                "title": title,
                "cluster_name": context_name,
                "items": diff_items,
            }
            if emitted_diff_capability:
                payload["_report_emitted_capability"] = emitted_diff_capability
            return json.dumps(payload, ensure_ascii=False)

        bulk_repair_tool = StructuredTool.from_function(
            coroutine=_generate_repair_report,
            name="generate_repair_report",
            description=(
                "生成修复对比报告（通用工具，适用于任何领域）。\n\n"
                "【核心原则】报告只包含用户问的内容！\n"
                "- 用户问某个特定工作负载 → target_names=['工作负载名'] 必填\n"
                "- 用户问全部 → target_names 留空\n\n"
                "【调用规则】\n"
                "- items 可以留空，工具会自动从分析缓存生成，然后用 target_names 过滤\n"
                "- target_names 是范围过滤器，自动生成的内容会被过滤到只含这些目标\n"
                "- expected_target_count 填有问题的目标数量\n\n"
                "【如需自定义 items】\n"
                "- ⚠️ 只能调用一次！所有目标的所有问题放在同一个 items 数组中\n"
                "- fix_command：必填（如 kubectl patch deploy/x -n ns -p '{...}'）\n\n"
                "group_by: target=按目标聚合 / category=按类别聚合 / all=全部合一"
            ),
            args_schema=BulkRepairInput,
        )
        return bulk_repair_tool

    @staticmethod
    def _match_repair_group_reply(group_by: str) -> str | None:
        """用户回复能对上展示方式时返回维度，对不上返回 None。"""
        value = str(group_by or "").strip().lower()
        if not value:
            return None
        if value in {"category", "target", "scope", "severity", "all"}:
            return value
        if value == "namespace" or "空间" in value or "namespace" in value or "schema" in value:
            return "scope"
        if "等级" in value or "severity" in value or "高危" in value or "风险" in value:
            return "severity"
        if "工作负载" in value or "目标" in value or "target" in value:
            return "target"
        if "类别" in value or "问题" in value or "category" in value:
            return "category"
        if "全部" in value or "一次性" in value or "直接展示" in value or "single" in value:
            return "all"
        return None

    async def _emit_k8s_repair_report(self, analysis: dict, group_by: str, config: RunnableConfig, output_messages: list | None) -> None:
        deployments = analysis.get("deployments") or analysis.get("_deployments_full") or []
        analysis_cache = {
            "deployments": deployments if isinstance(deployments, list) else [],
            "cluster_name": analysis.get("cluster_name") or "Kubernetes",
        }
        repair_tool = self._build_bulk_repair_tool(analysis_cache)
        repair_result = await repair_tool.ainvoke(
            {
                "title": "K8S 配置修复对比",
                "context_name": analysis_cache["cluster_name"],
                "items": [],
                "target_names": [],
                "expected_target_count": int(analysis.get("problematic") or 0),
                "group_by": group_by,
            },
            config=config,
        )
        if output_messages is not None:
            output_messages.append(
                ToolMessage(
                    name="generate_repair_report",
                    tool_call_id=f"deterministic-repair-{uuid.uuid4().hex[:8]}",
                    content=str(repair_result or ""),
                )
            )
        try:
            parsed_repair = json.loads(repair_result) if isinstance(repair_result, str) else repair_result
        except (json.JSONDecodeError, TypeError):
            parsed_repair = None
        emitted = False
        if isinstance(parsed_repair, dict) and parsed_repair.get("items"):
            emitted = parsed_repair.get("_report_emitted_capability") == "repair_diff_report"
            if not emitted:
                emitted = bool(await self._aemit_report_event("repair_diff_report", parsed_repair, config=config))
        if output_messages is not None:
            status = "已生成修复对比报告，未执行修复。" if emitted else "无法确认修复对比报告已生成，未执行修复。"
            output_messages.append(AIMessage(content=status))

    async def _run_pending_k8s_repair_workflow(
        self,
        messages: list,
        config: RunnableConfig,
        *,
        output_messages: list | None = None,
    ) -> bool:
        """分析后终止并询问展示方式；下一轮命中标记时直接出修复对比。"""
        if not (self._enable_config_analysis_report() and self._enable_repair_diff_report()):
            return False

        configurable = (config or {}).get("configurable", {}) if isinstance(config, dict) else {}
        if not isinstance(configurable, dict):
            configurable = {}
        graph_request = configurable.get("graph_request")
        extra = getattr(graph_request, "extra_config", None) if graph_request is not None else None
        can_ask = allows_user_questions(extra)
        pending = extra.get("pending_question") if isinstance(extra, dict) else None
        if can_ask and isinstance(pending, dict) and pending.get("kind") == KIND_K8S_REPAIR_MODE:
            user_message = str(getattr(graph_request, "user_message", "") or getattr(graph_request, "graph_user_message", "") or "")
            group_by = self._match_repair_group_reply(user_message)
            if not group_by:
                extra.pop("pending_question", None)
                return False
            analysis = pending.get("k8s_analysis") if isinstance(pending.get("k8s_analysis"), dict) else {}
            await self._emit_k8s_repair_report(analysis, group_by, config, output_messages)
            extra.pop("pending_question", None)
            return True

        analysis = find_pending_k8s_analysis_choice(messages)
        if not analysis:
            return False

        choice_args = build_repair_mode_choice_args(analysis)
        execution_id = str(configurable.get("execution_id") or "")
        deployments = analysis.get("_deployments_full") or take_k8s_analysis_details(execution_id) or []
        k8s_analysis = {
            "deployments": deployments if isinstance(deployments, list) else [],
            "cluster_name": analysis.get("cluster_name") or "Kubernetes",
            "problematic": int(analysis.get("problematic") or 0),
            "issues_detail": analysis.get("issues_detail"),
        }
        if not can_ask:
            await self._emit_k8s_repair_report(k8s_analysis, "all", config, output_messages)
            return True
        question_text, tool_message = finalize_user_choice(
            question=str(choice_args.get("question") or "请选择修复展示方式"),
            question_type=str(choice_args.get("question_type") or "single_select"),
            options=choice_args.get("options"),
            config=config,
            messages=messages,
            tool_call_id=f"deterministic-choice-{uuid.uuid4().hex[:8]}",
            kind=KIND_K8S_REPAIR_MODE,
            k8s_analysis=k8s_analysis,
        )
        if output_messages is not None:
            output_messages.append(tool_message)
            output_messages.append(AIMessage(content=question_text))
        return True
