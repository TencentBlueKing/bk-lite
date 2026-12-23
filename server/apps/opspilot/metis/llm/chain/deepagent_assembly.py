"""DeepAgent middleware and lightweight-path assembly helpers extracted from node.py."""

from __future__ import annotations

import json
import re
from pathlib import Path

from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.agent.tool_execution_planner import is_pod_restart_reason_query
from apps.opspilot.metis.llm.chain.entity import HIDE_PLANNED_STEP_TEXT_KEY, PLANNED_FINAL_TEXT_KEY
from apps.opspilot.metis.llm.common.tool_failure import find_paginated_rows, find_record_rows, flatten_record, is_tool_result_failure
from apps.opspilot.metis.llm.tools.resident_builtins import lightweight_invoke_names
from apps.opspilot.services.conversation_skill_package import PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL, skill_package_request_needs_planner
from apps.opspilot.services.ppt_master_runtime import execution_guidance, is_ppt_master_package
from apps.opspilot.services.skill_package.materializer import skill_dir_name

# HITL/选择卡、常驻内置和技能包成稿会进目录，但不算业务工具：无业务工具的寒暄仍走轻量直答。
_LIGHTWEIGHT_NON_BUSINESS_TOOL_NAMES = frozenset({"request_user_choice", PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL}) | lightweight_invoke_names()

# 步间正文上限。结构化关键字段单独保留，避免被正文或 400 字切片切掉。
_STEP_SUMMARY_MAX_CHARS = 1200
_CARRY_OVER_MARKER = "【本步已取得的结构化结果，后续步骤直接引用】"
_CARRY_OVER_MAX_CHARS = 8000
_CARRY_OVER_TRUNCATED = "…结构化结果已截断"
_CARRY_OVER_KEEP_PREFIXES = (
    "returned=",
    "rows_truncated=",
    "monitor_obj_id=",
    "instance_id=",
    "metric_id=",
    "metric=",
)

# 监控工具额外标出后续调用要用的 id，不把别的工具的 id 改写成 instance_id。
# 任意列表再按原字段名保留短标量，写文件的下一步才能展开明细，而不是只看到总数。
_MONITOR_OBJECT_TOOLS = frozenset({"monitor_list_objects"})
_MONITOR_INSTANCE_TOOLS = frozenset({"monitor_list_object_instances"})
_MONITOR_METRIC_TOOLS = frozenset({"monitor_list_object_metrics"})
_ROW_FACT_LIMIT = 20
_ROW_FIELD_LIMIT = 12
_ROW_VALUE_LIMIT = 80


def _clip_fact_text(text: str) -> str:
    if not text:
        return ""
    if len(text) > _ROW_VALUE_LIMIT:
        return text[:_ROW_VALUE_LIMIT]
    return text


_EVIDENCE_BRIEF_MAX_CHARS = 6000
_QUESTION_STOPWORDS = (
    "我们",
    "这边",
    "好像",
    "顾客",
    "帮我",
    "看看",
    "什么",
    "问题",
    "请问",
    "一下",
    "现在",
    "怎么",
    "如何",
    "是否",
)
_QUESTION_STOPCHARS = "你说的吗呢吧啊呀"


def _question_match_text(question: str) -> str:
    text = re.sub(r"[\s\W_]+", "", str(question or ""), flags=re.UNICODE)
    for word in sorted(_QUESTION_STOPWORDS, key=len, reverse=True):
        text = text.replace(word, "")
    for char in _QUESTION_STOPCHARS:
        text = text.replace(char, "")
    return text


def _shares_question_text(question_text: str, record_text: str) -> bool:
    if len(question_text) < 2 or len(record_text) < 2:
        return False
    previous = [0] * (len(record_text) + 1)
    for char in question_text:
        current = [0] * (len(record_text) + 1)
        for index, record_char in enumerate(record_text, 1):
            if char == record_char:
                current[index] = previous[index - 1] + 1
                if current[index] >= 2:
                    return True
        previous = current
    for start, first in enumerate(question_text):
        for second in question_text[start + 1 : start + 4]:
            if first == second:
                continue
            position = record_text.find(first)
            if position >= 0 and record_text.find(second, position + 1) >= 0:
                return True
    return False


def _payload_has_endpoints(node, depth: int = 0) -> bool:
    if depth > 6 or not isinstance(node, dict):
        return False
    if isinstance(node.get("endpoints"), list):
        return True
    for key, value in node.items():
        if key in {"coverage", "index"}:
            continue
        if isinstance(value, dict) and _payload_has_endpoints(value, depth + 1):
            return True
    return False


def _find_detail_record(node, depth: int = 0):
    if depth > 6 or not isinstance(node, dict):
        return None
    flat = flatten_record(node)
    if isinstance(flat, dict):
        markers = sum(1 for key in ("title", "content", "message", "alert_id") if str(flat.get(key) or "").strip())
        nested = any(isinstance(flat.get(key), (dict, list)) for key in ("data", "body", "items", "endpoints"))
        if markers >= 2 and not nested:
            return flat
    for key, value in node.items():
        if key in {"coverage", "index", "endpoints"}:
            continue
        found = _find_detail_record(value, depth + 1)
        if found is not None:
            return found
    return None


def _carry_over_keep_rank(fact: str) -> int:
    """额度不够时先留覆盖标记、指标值和后续调用要用的 id。"""
    if fact.startswith(("returned=", "rows_truncated=")):
        return 0
    if "value=" in fact and ("metric_id=" in fact or "instance_id=" in fact):
        return 0
    if fact.startswith(_CARRY_OVER_KEEP_PREFIXES):
        return 1
    return 2


def _carry_over_facts_len(facts: list[str]) -> int:
    if not facts:
        return 0
    return sum(len(fact) for fact in facts) + len(facts) - 1


def _fit_carry_over_facts(facts: list[str], budget: int) -> tuple[list[str], bool]:
    if _carry_over_facts_len(facts) <= budget:
        return list(facts), False
    selected = [False] * len(facts)
    used = 0
    kept = 0
    for rank in (0, 1, 2):
        for index, fact in enumerate(facts):
            if selected[index] or _carry_over_keep_rank(fact) != rank:
                continue
            extra = len(fact) + (1 if kept else 0)
            if used + extra > budget:
                continue
            selected[index] = True
            used += extra
            kept += 1
    fitted = [fact for index, fact in enumerate(facts) if selected[index]]
    return fitted, len(fitted) != len(facts)


def _render_carry_over_facts(facts: list[str]) -> str:
    fitted, truncated = _fit_carry_over_facts(facts, _CARRY_OVER_MAX_CHARS)
    if not truncated:
        return "\n".join(fitted)
    reserve = len(_CARRY_OVER_TRUNCATED) + 1
    fitted, _ = _fit_carry_over_facts(facts, max(_CARRY_OVER_MAX_CHARS - reserve, 0))
    body = "\n".join(fitted)
    if body:
        return body + "\n" + _CARRY_OVER_TRUNCATED
    return _CARRY_OVER_TRUNCATED


def clip_carry_over(carry_over: str) -> str:
    text = carry_over or ""
    if not text:
        return ""
    marker = ""
    body = text
    if text.startswith(_CARRY_OVER_MARKER):
        marker = _CARRY_OVER_MARKER
        body = text[len(_CARRY_OVER_MARKER) :].lstrip("\n")
    had_truncated = _CARRY_OVER_TRUNCATED in body.splitlines()
    lines = [line for line in body.splitlines() if line and line != _CARRY_OVER_TRUNCATED]
    rendered = _render_carry_over_facts(lines)
    if had_truncated and _CARRY_OVER_TRUNCATED not in rendered.splitlines():
        rendered = (rendered + "\n" if rendered else "") + _CARRY_OVER_TRUNCATED
    if marker:
        return marker + ("\n" + rendered if rendered else "")
    return rendered


def _list_item_fact_text(item) -> str:
    """列表元素里的短标量；人名对象取 name，否则 username。"""
    if isinstance(item, dict):
        raw = item.get("name") or item.get("username") or ""
        if raw == "":
            return ""
        return " ".join(str(raw).split())
    if isinstance(item, bool) or not isinstance(item, (str, int, float)):
        return ""
    return " ".join(str(item).split())


class DeepAgentAssemblyMixin:
    """Mixin for ToolsNodes; extracted without behavior change."""

    def _build_interrupt_on(self, graph_request, tools) -> dict | None:
        """approval_config -> deepagents interrupt_on（人工审批 HITL）。

        approval_config.tools 为空且启用 = 对所有业务工具审批（排除 deepagents 内置工具）。
        启用时还会并入 metadata.approval.required 的工具（如 exec_in_pod）。
        审批关闭时不并入，避免 RCA 诊断命令被无条件 HITL。
        """
        approval = getattr(graph_request, "approval_config", None)
        if not approval or not getattr(approval, "enabled", False):
            return None
        named = list(getattr(approval, "tools", None) or [])
        required_meta = self._approval_required_tool_names(tools)
        if named:
            target_names = list(dict.fromkeys([*named, *required_meta]))
        else:
            target_names = [t.name for t in (tools or []) if getattr(t, "name", None) and t.name not in self.DEEPAGENT_BUILTIN_TOOL_NAMES]
        if not target_names:
            return None
        return {name: True for name in target_names}

    @staticmethod
    def _approval_required_tool_names(tools) -> list[str]:
        names = []
        for item in tools or []:
            name = getattr(item, "name", None)
            meta = getattr(item, "metadata", None)
            if not name or not isinstance(meta, dict):
                continue
            approval_meta = meta.get("approval")
            if isinstance(approval_meta, dict) and approval_meta.get("required"):
                names.append(name)
        return names

    @staticmethod
    def _business_tool_names(tools) -> list[str]:
        """去掉选择卡和常驻附件后的业务工具名。空计划直答只列举这些。"""
        names = []
        for tool in tools or []:
            name = str(getattr(tool, "name", "") or "")
            if name and name not in _LIGHTWEIGHT_NON_BUSINESS_TOOL_NAMES:
                names.append(name)
        return names

    @staticmethod
    def _catalog_has_business_tools(tools) -> bool:
        """目录里是否有会打断轻量直答的业务工具。HITL/选择卡和常驻附件不算。"""
        return bool(DeepAgentAssemblyMixin._business_tool_names(tools))

    @staticmethod
    def _skill_package_request_needs_planner(tools, user_message: str, conversation_messages=None) -> bool:
        """成稿工具不算业务工具，但用户明确要求做成技能包时必须进入规划。"""
        return skill_package_request_needs_planner(tools, user_message, conversation_messages)

    @staticmethod
    def _should_use_lightweight_direct_reply(tools, skill_sources) -> bool:
        """无业务工具且无技能包时走轻量直答，避免规划器 + DeepAgent 内置工具烧 token。"""
        if DeepAgentAssemblyMixin._catalog_has_business_tools(tools):
            return False
        return not bool(skill_sources)

    @staticmethod
    def _should_use_lightweight_after_empty_plan(plan) -> bool:
        """规划器判定无需执行步骤时，跳过 DeepAgent/FS（含已启用技能包的寒暄场景）。"""
        return not bool(getattr(plan, "steps", None))

    _MARKDOWN_TABLE_RE = re.compile(r"\|[^\n]+\|\s*\n\s*\|?\s*:?-{3,}", re.MULTILINE)

    _STEP_STUB_RE = re.compile(r"^执行结果\s*\d+\s*$")
    _EVIDENCE_NOTE_RE = re.compile(r"日志获取完成|关键证据确认|证据链已闭环|本步证据")
    _INVESTIGATION_DUMP_RE = re.compile(r"事件描述|事件总结|涉及对象清单|异常对象名单|链路分析|数据分析|调查结论|诊断结论")
    # 最后一步写成「接下来将…」过渡句：正文末尾仍在预告下一步，不算终稿。
    _TRANSITIONAL_STEP_RE = re.compile(r"(接下来将|接下来我们|下一步将|下一步我们|随后将|下面将|" r"继续排查|继续分析|继续验证|即将排查|即将分析|将进行(排查|分析|验证|查询))")
    _RCA_REQUIRED_HEADINGS = ("事件概述", "异常对象清单", "根因分析", "修复建议")
    _RESTART_REASON_REQUIRED_HEADINGS = ("对象与结论", "证据", "原因")
    HIDE_PLANNED_STEP_TEXT_KEY = HIDE_PLANNED_STEP_TEXT_KEY

    @classmethod
    def _iter_planned_assistant_text(cls, messages):
        for message in messages or []:
            if not isinstance(message, AIMessage):
                continue
            if getattr(message, "tool_calls", None):
                continue
            text = str(getattr(message, "content", "") or "").strip()
            if text:
                yield text

    @classmethod
    def _planned_output_has_markdown_table(cls, messages) -> bool:
        return any(cls._MARKDOWN_TABLE_RE.search(text) for text in cls._iter_planned_assistant_text(messages))

    @classmethod
    def _looks_like_repeated_investigation(cls, text: str) -> bool:
        """同一份正文里反复贴事件/清单/结论，还不是一份终稿。"""
        body = text or ""
        return body.count("事件概述") >= 2 or body.count("事件描述") >= 2 or body.count("调查结论") >= 2 or body.count("异常对象清单") >= 2

    @classmethod
    def _looks_like_complete_rca_report(cls, text: str) -> bool:
        """助手「输出格式」：以 RCA 报告为标题，含事件概述/清单/根因/修复，且未重复粘贴。"""
        body = text or ""
        if "RCA 报告" not in body:
            return False
        if cls._looks_like_repeated_investigation(body):
            return False
        return all(heading in body for heading in cls._RCA_REQUIRED_HEADINGS)

    @classmethod
    def _looks_like_complete_restart_reason_report(cls, text: str) -> bool:
        """重启原因助手终稿：时间基准可省略，禁止套告警 RCA 标题。"""
        body = text or ""
        if "RCA 报告" in body:
            return False
        if cls._looks_like_repeated_investigation(body):
            return False
        return all(heading in body for heading in cls._RESTART_REASON_REQUIRED_HEADINGS)

    @staticmethod
    def _planned_report_mode(*, user_message: str = "", agent_system_prompt: str = "") -> str:
        """分步终稿模板：重启原因 / 告警 RCA / 其它，互不套用。"""
        prompt = agent_system_prompt or ""
        if is_pod_restart_reason_query(user_message, prompt):
            return "restart_reason"
        if "Kubernetes 集群 RCA 助手" in prompt or "告警怎么读" in prompt:
            return "alert_rca"
        if "输出格式" in prompt and "RCA 报告" in prompt:
            return "alert_rca"
        return "default"

    @classmethod
    def _looks_like_step_investigation_dump(cls, text: str) -> bool:
        """分步调查草稿（事件描述/链路分析/调查结论），不是输出格式里的 RCA。"""
        body = text or ""
        if cls._looks_like_complete_rca_report(body):
            return False
        return bool(cls._INVESTIGATION_DUMP_RE.search(body))

    @classmethod
    def _looks_like_evidence_note(cls, text: str) -> bool:
        """取证过程要点或调查草稿，还不是助手「输出格式」里的完整 RCA 报告。"""
        body = text or ""
        if cls._looks_like_complete_rca_report(body) or cls._looks_like_complete_restart_reason_report(body):
            return False
        if cls._looks_like_step_investigation_dump(body) or cls._looks_like_repeated_investigation(body):
            return True
        return bool(cls._EVIDENCE_NOTE_RE.search(body))

    @classmethod
    def _looks_like_transitional_step_answer(cls, text: str) -> bool:
        """最后一步末尾仍在预告「接下来将…」，不是给用户的终稿。"""
        body = (text or "").strip()
        if not body:
            return False
        if cls._looks_like_complete_rca_report(body) or cls._looks_like_complete_restart_reason_report(body):
            return False
        tail = body[-160:] if len(body) > 160 else body
        return bool(cls._TRANSITIONAL_STEP_RE.search(tail))

    @classmethod
    def _summarize_planned_step_messages(cls, messages) -> str:
        """步间摘要：调查草稿改留工具结果，避免后续步把整份报告再贴一遍。

        正文是模型自己的话，常常不含后续步要用的结构化 ID（如 monitor instance_id）。
        因此无论正文是否被采信，都额外把本步工具结果里的关键字段补进摘要尾部，
        避免「上一步查到了 ID，下一步却拿不到」而被迫空参重试。
        """
        ai_text = ""
        for message in reversed(list(messages or [])):
            if isinstance(message, AIMessage) and not getattr(message, "tool_calls", None):
                ai_text = str(getattr(message, "content", "") or "").strip()
                if ai_text:
                    break
        unapplied = cls._unapplied_dashboard_reply(messages)
        if unapplied and ai_text and cls._claims_dashboard_applied(ai_text):
            ai_text = unapplied
        carry_over = cls._step_structured_carry_over(messages)
        if ai_text and not cls._looks_like_evidence_note(ai_text) and not cls._looks_like_step_investigation_dump(ai_text):
            return cls._join_step_summary(ai_text[:1200], carry_over)
        tool_bits: list[str] = []
        for message in messages or []:
            if not isinstance(message, ToolMessage):
                continue
            name = str(getattr(message, "name", "") or "tool")
            tool_bits.append(f"{name}: {str(getattr(message, 'content', '') or '')[:400]}")
        if tool_bits:
            tool_summary = "；".join(tool_bits)[:1200]
            if carry_over:
                return cls._join_step_summary(tool_summary, carry_over)
            return tool_summary
        if ai_text:
            return ai_text[:200]
        return "步骤已完成"

    @classmethod
    def _join_step_summary(cls, summary: str, carry_over: str) -> str:
        """正文单独截断，结构化字段另计额度并放在前面，避免 ID 被正文挤掉。"""
        body = (summary or "").strip()[:_STEP_SUMMARY_MAX_CHARS]
        if not carry_over:
            return body
        facts = clip_carry_over(carry_over)
        prose = body[:400]
        if not prose:
            return facts
        return f"{facts}\n{prose}"

    @classmethod
    def _summarize_planned_step_for_limit_continue(cls, messages) -> str:
        """上限续跑卡片用的已有结论：保留工具结构化字段，去掉触顶终止文案。"""
        from apps.opspilot.metis.llm.middleware.planned_execution_limits import filter_messages_without_limit_stop, scrub_limit_markers_from_summary

        filtered = filter_messages_without_limit_stop(messages)
        source = filtered or list(messages or [])
        carry_over = cls._step_structured_carry_over(source)
        summary = cls._summarize_planned_step_messages(source)
        if carry_over and _CARRY_OVER_MARKER not in summary:
            summary = cls._join_step_summary(summary, carry_over)
        return scrub_limit_markers_from_summary(summary)

    @classmethod
    def _step_structured_carry_over(cls, messages) -> str:
        """从本步工具结果里提取后续步要用的结构化关键字段。

        监控查全部主机时 step 3 要用上一步查到的 instance_id 查时序；
        模型正文通常只写「已获取 1 个主机实例」，不含 ID，必须显式带过去。
        """
        facts: list[str] = []
        seen: set[str] = set()
        for message in messages or []:
            if not isinstance(message, ToolMessage):
                continue
            if is_tool_result_failure(getattr(message, "content", None), str(getattr(message, "status", "") or "")):
                continue
            for fact in cls._tool_result_structured_facts(str(getattr(message, "name", "") or ""), getattr(message, "content", None)):
                if fact in seen:
                    continue
                seen.add(fact)
                facts.append(fact)
        if not facts:
            return ""
        return clip_carry_over(_CARRY_OVER_MARKER + "\n" + "\n".join(facts))

    @classmethod
    def _dashboard_source_facts(cls, payload: dict) -> list[str]:
        """检索目录的 id、名称、标签、图表和字段。搭盘下一步只能靠这些，不能改用别的源。"""
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        candidates = data.get("candidates")
        if not isinstance(candidates, list):
            nested = payload.get("candidates")
            candidates = nested if isinstance(nested, list) else []
        catalog = data.get("catalog") is True
        if catalog:
            intro = "这是数据源目录咨询。按候选的名称、说明、图表和参数直接回答。推荐只写名称，例如「优先用受控监控指标趋势」，禁止写 id=数字。chart_type 为空表示只提供选项、不出图。不要调用 prepare_dashboard_proposal，不要改画布。"
        else:
            intro = (
                "一张盘要混用不同数据源和图表。概览源最多两个 single 或 gauge，其余组件改用 charts 里带 pie、topN、line、table 的其他 dataSource。"
                "不要把同一个源的每个数字都做成卡片。不要让用户挑选指标。prepare 的 dataSource 必须填下面的数字。回复用户时用名称。"
                "参数下拉由你按 optionSource 的名称和说明决定，不要按字段名自动配对。"
            )
        facts = [intro]
        for row in candidates:
            if not isinstance(row, dict):
                continue
            if catalog:
                if not str(row.get("name") or "").strip():
                    continue
            elif row.get("id") in (None, ""):
                continue
            tags = ",".join(str(tag) for tag in (row.get("tags") or []) if tag not in (None, ""))
            charts = ",".join(str(chart) for chart in (row.get("chart_type") or []) if chart not in (None, ""))
            fields = []
            for field in (row.get("fields") or [])[:6]:
                if isinstance(field, dict) and field.get("name"):
                    label = str(field["name"])
                    title = str(field.get("title") or "").strip()
                    if title and title != label:
                        label = f"{label}({title})"
                    fields.append(label)
                elif isinstance(field, str) and field:
                    fields.append(field)
            if catalog:
                fact = f"name={row.get('name') or ''}"
            else:
                fact = f"dataSource={row.get('id')} name={row.get('name') or ''}"
            if tags:
                fact += f" tag={tags}"
            if charts:
                fact += f" charts={charts}"
            if fields:
                fact += f" fields={','.join(fields)}"
            facts.append(fact)
        if not catalog:
            for row in data.get("optionSources") or []:
                if not isinstance(row, dict) or row.get("id") in (None, ""):
                    continue
                fields = []
                for field in (row.get("fields") or [])[:6]:
                    if isinstance(field, dict) and field.get("name"):
                        fields.append(str(field["name"]))
                    elif isinstance(field, str) and field:
                        fields.append(field)
                fact = f"optionSource={row.get('id')} name={row.get('name') or ''}"
                if fields:
                    fact += f" fields={','.join(fields)}"
                facts.append(fact)
        return facts

    @classmethod
    def _tool_result_structured_facts(cls, tool_name: str, content) -> list[str]:
        """监控和仪表盘保留调用链要用的 id。其余列表按原字段名留下短标量。"""
        payload = cls._parse_tool_result_payload(content)
        if payload is None:
            return []
        if tool_name == "search_data_sources":
            return cls._dashboard_source_facts(payload)
        facts: list[str] = []
        facts.extend(cls._limit_slice_facts(payload))
        facts.extend(cls._metric_series_facts(payload))
        for row in cls._rows_of(payload):
            row = flatten_record(row)
            if not isinstance(row, dict):
                continue
            # 列对象类型返回的对象 id 可能正是后续要用的 monitor_obj_id。
            if tool_name in _MONITOR_OBJECT_TOOLS:
                obj_id = str(row.get("id") or "").strip()
                obj_name = str(row.get("name") or "").strip()
                if obj_id and obj_id not in ("0", "None"):
                    facts.append(f"monitor_obj_id={obj_id}" + (f"（{obj_name}）" if obj_name else ""))
                continue
            # 只有列实例的结果里 id 才是 instance_id；列指标时 id 无意义。
            if tool_name in _MONITOR_INSTANCE_TOOLS:
                instance_id = str(row.get("instance_id") or row.get("id") or "").strip()
                label = str(row.get("name") or row.get("ip") or "").strip()
                if instance_id and instance_id not in ("0", "None"):
                    facts.append(f"instance_id={instance_id}" + (f"（{label}）" if label else ""))
                continue
            if tool_name in _MONITOR_METRIC_TOOLS:
                metric = str(row.get("name") or "").strip()
                if metric:
                    facts.append(f"metric={metric}")
        facts.extend(cls._record_row_facts(payload))
        facts.extend(cls._index_row_facts(payload))
        return facts

    @classmethod
    def _index_row_facts(cls, payload: dict) -> list[str]:
        """索引已经是每行的短字段。摘要按索引带走，避免只留下前 20 行。"""
        index = payload.get("index") if isinstance(payload, dict) else None
        if not isinstance(index, list):
            return []
        facts = []
        for row in index:
            if not isinstance(row, dict):
                continue
            parts = []
            for key, value in row.items():
                if not isinstance(key, str) or not key.strip():
                    continue
                text = cls._scalar_fact_text(value)
                if text:
                    parts.append(f"{key}={text}")
            if parts:
                facts.append(" ".join(parts))
        return facts

    @classmethod
    def _record_row_facts(cls, payload: dict) -> list[str]:
        """列表里的标量按原字段名带走。过长文本截到 80 字；人名对象取 name 或 username。"""
        rows = [flatten_record(row) for row in cls._rows_of(payload)]
        rows = [row for row in rows if isinstance(row, dict)]
        shown_rows = rows[:_ROW_FACT_LIMIT]
        facts = []
        for row in shown_rows:
            parts = []
            for key, value in row.items():
                if not isinstance(key, str) or not key.strip():
                    continue
                text = cls._scalar_fact_text(value)
                if not text:
                    continue
                parts.append(f"{key}={text}")
                if len(parts) >= _ROW_FIELD_LIMIT:
                    break
            if parts:
                facts.append(" ".join(parts))
        total = cls._declared_row_total(payload)
        if total is None:
            total = len(rows)
        if total > len(shown_rows) or len(rows) > _ROW_FACT_LIMIT:
            facts.append(f"rows_truncated=true shown={len(shown_rows)} total={total}")
        return facts

    @staticmethod
    def _declared_row_total(payload) -> int | None:
        """列表接口已经给出的总数。告警是 data.count，其它列表还有 total / total_count。"""
        if not isinstance(payload, dict):
            return None
        found = find_paginated_rows(payload)
        containers = []
        if found is not None:
            containers.append(found[1])
        data = payload.get("data")
        containers.extend([data, payload] if isinstance(data, dict) else [payload])
        for container in containers:
            if not isinstance(container, dict):
                continue
            for key in ("count", "total", "total_count"):
                value = container.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    continue
                return value
        return None

    @staticmethod
    def _scalar_fact_text(value) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, str):
            return _clip_fact_text(" ".join(value.split()))
        if isinstance(value, list):
            parts = []
            for item in value:
                text = _list_item_fact_text(item)
                if text:
                    parts.append(text)
                if len(parts) == 3:
                    break
            return _clip_fact_text(",".join(parts))
        return ""

    @staticmethod
    def _rows_of(payload) -> list:
        """工具结果里的记录行；监控 list_* 返回 data 为行列表。"""
        found = find_paginated_rows(payload) if isinstance(payload, dict) else None
        if found is not None:
            return found[0]
        located = find_record_rows(payload) if isinstance(payload, dict) else None
        if located is not None:
            return located[0]
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("items", "results", "instances", "list"):
                value = data.get(key)
                if isinstance(value, list):
                    return value
        return []

    @staticmethod
    def _limit_slice_facts(payload: dict) -> list[str]:
        located = find_record_rows(payload) if isinstance(payload, dict) else None
        if located is None:
            return []
        rows, container = located
        limit = container.get("limit")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return []
        if len(rows) < limit:
            return [f"returned={len(rows)} limit={limit} truncated=false"]
        return [f"returned={len(rows)} limit={limit} truncated=true"]

    @classmethod
    def _metric_series_facts(cls, payload: dict) -> list[str]:
        facts: list[str] = []
        cls._collect_metric_series_facts(payload, facts)
        return facts

    @classmethod
    def _collect_metric_series_facts(cls, node, facts: list[str], depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, list):
            for item in node:
                cls._collect_metric_series_facts(item, facts, depth + 1)
            return
        if not isinstance(node, dict):
            return
        series = node.get("series")
        if isinstance(series, list):
            metric_id = node.get("metric_id")
            instance_id = str(node.get("instance_id") or "").strip()
            if not series:
                parts = []
                if metric_id not in (None, ""):
                    parts.append(f"metric_id={metric_id}")
                if instance_id:
                    parts.append(f"instance_id={instance_id}")
                parts.append("series_empty=true")
                facts.append(" ".join(parts))
            for item in series:
                if not isinstance(item, dict):
                    continue
                labels = item.get("labels") if isinstance(item.get("labels"), dict) else {}
                point = item.get("point")
                points = item.get("points")
                if not isinstance(point, dict) and isinstance(points, list) and points:
                    point = next(
                        (candidate for candidate in reversed(points) if isinstance(candidate, dict) and candidate.get("value") not in (None, "")),
                        points[-1] if isinstance(points[-1], dict) else None,
                    )
                parts = []
                if metric_id not in (None, ""):
                    parts.append(f"metric_id={metric_id}")
                label_instance = str(labels.get("instance_id") or instance_id or "").strip()
                if label_instance:
                    parts.append(f"instance_id={label_instance}")
                path = str(labels.get("path") or "").strip()
                if path:
                    parts.append(f"path={path}")
                if isinstance(point, dict) and point.get("value") not in (None, ""):
                    parts.append(f"value={point.get('value')}")
                if parts:
                    facts.append(" ".join(parts))
        for key, value in node.items():
            if key == "series":
                continue
            cls._collect_metric_series_facts(value, facts, depth + 1)

    @staticmethod
    def _parse_tool_result_payload(content):
        if isinstance(content, dict):
            return content
        if not isinstance(content, str):
            return None
        text = content.strip()
        if not text or text[0] not in "{[":
            return None
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, TypeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None

    @classmethod
    def _planned_step_already_answered(cls, messages) -> bool:
        """步骤已写出给用户看的正文时，跳过总结轮，避免再复述一遍。"""
        for text in reversed(list(cls._iter_planned_assistant_text(messages))):
            if cls._looks_like_evidence_note(text):
                return False
            if cls._looks_like_transitional_step_answer(text):
                return False
            if cls._looks_like_complete_rca_report(text):
                return True
            if cls._looks_like_complete_restart_reason_report(text):
                return True
            if any(heading in text for heading in cls._RCA_REQUIRED_HEADINGS):
                return False
            if cls._MARKDOWN_TABLE_RE.search(text):
                return True
            if cls._STEP_STUB_RE.match(text):
                return False
            return len(text) >= 15
        return False

    @classmethod
    def _should_skip_planned_summary(
        cls,
        messages,
        *,
        completed_step_count: int,
        report_mode: str = "default",
        require_formatted_report: bool = False,
    ) -> bool:
        """已有对应终稿时跳过总结轮。告警 RCA / 对象不可见时，调查草稿不算终稿。"""
        texts = list(cls._iter_planned_assistant_text(messages))
        if report_mode == "alert_rca":
            return any(cls._looks_like_complete_rca_report(text) for text in texts)
        if report_mode == "restart_reason":
            return any(cls._looks_like_complete_restart_reason_report(text) for text in texts)
        if require_formatted_report:
            return any(cls._looks_like_complete_rca_report(text) or cls._looks_like_complete_restart_reason_report(text) for text in texts)
        if cls._messages_have_evidence_records(messages):
            return False
        if not cls._planned_step_already_answered(messages):
            return False
        if completed_step_count <= 1:
            return True
        if any(cls._looks_like_complete_rca_report(text) or cls._looks_like_complete_restart_reason_report(text) for text in texts):
            return True
        return cls._planned_output_has_markdown_table(messages)

    @classmethod
    def _select_visible_planned_messages(cls, messages, *, summary_ran: bool) -> list:
        """分步过程只给用户看一份终稿：工具结果保留，正文只留最后一份作答。

        summary_ran 保留调用契约；有无 summary 都取 answers[-1]，避免中间表盖掉更晚的无表终稿。
        """
        visible: list = []
        answers: list = []
        stubs: list = []
        for message in messages or []:
            if isinstance(message, AIMessage) and not getattr(message, "tool_calls", None):
                text = str(getattr(message, "content", "") or "").strip()
                if not text:
                    continue
                if cls._STEP_STUB_RE.match(text):
                    stubs.append(message)
                    continue
                answers.append(message)
                continue
            visible.append(message)
        chosen = None
        if answers:
            chosen = answers[-1]
        elif stubs:
            chosen = stubs[-1]
        if chosen is not None:
            unapplied = cls._unapplied_dashboard_reply(messages)
            text = str(getattr(chosen, "content", "") or "")
            if unapplied and cls._claims_dashboard_applied(text):
                chosen = chosen.model_copy(update={"content": unapplied})
            visible.append(chosen)
        return visible

    _DASHBOARD_APPLY_TOOL = "prepare_dashboard_proposal"
    _FALSE_DASHBOARD_APPLY_RE = re.compile(r"已提交|已写入|已经写入|已经分组|已分组")
    _HONEST_DASHBOARD_MISS_RE = re.compile(r"未写入|没有写入|未能写入|没有改动")
    _UNAPPLIED_DASHBOARD_REPLY = "方案没有写入画布，当前仪表盘没有改动。"

    @classmethod
    def _claims_dashboard_applied(cls, text: str) -> bool:
        body = text or ""
        return bool(cls._FALSE_DASHBOARD_APPLY_RE.search(body)) and not bool(cls._HONEST_DASHBOARD_MISS_RE.search(body))

    @classmethod
    def _unapplied_dashboard_reply(cls, messages) -> str:
        """最后一次仪表盘方案没有写入时，返回给用户的那一句。后来有一次写入成功则没有。"""
        reply = ""
        for message in messages or []:
            if not isinstance(message, ToolMessage) or str(getattr(message, "name", "") or "") != cls._DASHBOARD_APPLY_TOOL:
                continue
            payload = cls._parse_tool_result_payload(getattr(message, "content", None))
            if not isinstance(payload, dict):
                continue
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            applied = payload.get("success") is True and data.get("ok") is True and isinstance(data.get("pageAction"), dict)
            if applied:
                reply = ""
                continue
            if payload.get("success") is False or payload.get("error") or data.get("ok") is False:
                reply = cls._UNAPPLIED_DASHBOARD_REPLY
        return reply

    @staticmethod
    def _set_hide_planned_step_text(graph_request, hidden: bool) -> None:
        extra = getattr(graph_request, "extra_config", None)
        if extra is None:
            graph_request.extra_config = extra = {}
        extra[HIDE_PLANNED_STEP_TEXT_KEY] = bool(hidden)

    @staticmethod
    def _set_planned_final_text(graph_request, text: str) -> None:
        extra = getattr(graph_request, "extra_config", None)
        if extra is None:
            graph_request.extra_config = extra = {}
        extra[PLANNED_FINAL_TEXT_KEY] = str(text or "").strip()

    @staticmethod
    def _plan_is_skills_only(candidate_plan) -> bool:
        """整份计划是否仅依赖技能运行时（无业务工具名）。"""
        from apps.opspilot.metis.llm.agent.tool_execution_planner import USE_SKILLS_TOOL_NAME

        steps = list(getattr(candidate_plan, "steps", None) or [])
        if not steps:
            return False
        for step in steps:
            tools = [str(name) for name in (getattr(step, "tools", None) or []) if str(name)]
            if not tools:
                return False
            if any(name != USE_SKILLS_TOOL_NAME for name in tools):
                return False
        return True

    @staticmethod
    def _skill_package_script_lines(package: dict) -> list[str]:
        pkg_id = skill_dir_name(package)
        if pkg_id == "skill" and not (package.get("package_id") or package.get("name")):
            return []
        extracted = package.get("extracted_root")
        scripts_dir = None
        if isinstance(extracted, Path):
            scripts_dir = extracted / "scripts"
        elif extracted:
            scripts_dir = Path(str(extracted)) / "scripts"
        if scripts_dir is not None and scripts_dir.parent.is_dir():
            names = []
            if scripts_dir.is_dir():
                names = sorted(
                    path.name
                    for path in scripts_dir.glob("*.py")
                    if path.is_file() and path.name != "bklite_entry.py" and not path.name.startswith("_")
                )
            entry = scripts_dir / "bklite_entry.py"
            if entry.is_file():
                if len(names) > 1:
                    return [f"- python3 /skills/{pkg_id}/scripts/bklite_entry.py {name}" for name in names]
                return [f"- python3 /skills/{pkg_id}/scripts/bklite_entry.py"]
            if names:
                return [f"- python3 /skills/{pkg_id}/scripts/{name}" for name in names]
            return []
        return [f"- python3 /skills/{pkg_id}/scripts/<脚本>.py"]

    @staticmethod
    def _authored_readable_skill_ids(packages) -> set[str]:
        ids = set()
        for package in packages or []:
            if not isinstance(package, dict):
                continue
            if str(package.get("source_type") or "") not in {"conversation", "github"}:
                continue
            pkg_id = str(package.get("package_id") or "").strip()
            if pkg_id:
                ids.add(pkg_id)
        return ids

    @staticmethod
    def _skill_only_step_guidance(packages: list | None = None, *, ppt_workspace: str = "") -> str:
        """纯技能步的硬约束：直跑脚本，禁止扫包/探环境。"""
        ppt_note = ""
        package_hints: list[str] = []
        for package in packages or []:
            if not isinstance(package, dict):
                continue
            if is_ppt_master_package(package) and str(ppt_workspace or "").strip():
                ppt_note = execution_guidance(ppt_workspace)
                continue
            package_hints.extend(DeepAgentAssemblyMixin._skill_package_script_lines(package))
        if ppt_note and not package_hints:
            return ppt_note
        authored = [
            package
            for package in packages or []
            if isinstance(package, dict)
            and not is_ppt_master_package(package)
            and str(package.get("source_type") or "") in {"conversation", "github"}
        ]
        authored_only = bool(authored) and len(authored) == len(
            [package for package in packages or [] if isinstance(package, dict) and not is_ppt_master_package(package)]
        )
        if authored_only and not package_hints:
            return "【技能包执行】这份没有脚本。先 read_file 正文和 references 下的文件，按正文做。不要发明 scripts 路径。"
        hint_lines = "\n".join(package_hints) if package_hints else "- python3 /skills/<包名>/scripts/<脚本>.py"
        if authored_only:
            return "【技能包执行】先 read_file 正文。有 references 时先读引用，再只执行下面的入口。\n可用脚本：\n" + hint_lines
        prefix = f"{ppt_note}\n" if ppt_note else ""
        return prefix + (
            "【技能包执行】连接参数已由平台注入，禁止 echo/$VAR/env/python -c 探测。"
            "禁止反复 read_file/ls/grep 扫技能包。"
            "禁止 --help/-h，禁止 2>&1 | head 或任何管道/重定向；用法已在本提示，不要先探命令。"
            "必须使用下列真实脚本路径，禁止发明文件名。"
            "直接 execute 查询，例如："
            'python3 /skills/ad-domain-ops/scripts/ad_search.py --query "*" --type user --limit 10 --attrs sAMAccountName。'
            "脚本 ok=true（含空结果）后立即用一张表回答并结束本步。"
            "401、凭据无效、连接失败、解密失败或脚本 AttributeError 等实现异常时不要重试，把错误原样告诉用户并结束本步。"
            "403 仅在可换查询范围时最多改参 1 次，否则把权限错误告诉用户。\n"
            f"可用脚本：\n{hint_lines}"
        )

    _REPORTED_FAILURE_ATTRIBUTION = (
        "用户所问的故障只按写明该故障的证据归因。"
        "证据正文写到用户所问的业务结果时，把它留在这条故障里，即使报错句子不同。"
        "查询结果里写到该业务结果的其他记录要写进这条故障。"
        "查询结果里同时出现、正文没有写到该业务结果的异常要单独列出，并写明它不是该故障的原因。"
        "正文没有写到该业务结果的另一条告警、另一种错误或另一项资源异常，不能写成该故障的原因或加重因素。"
        "例如日志只写缓存写入失败时，不能把它改写成用户所问的业务失败。"
        "故障证据里写出的地址就是该故障的地址。清单里没查到这个地址，不能改成清单里另一个地址，也不要让用户在这两个地址之间确认。"
        "查询结果里没有出现的错误码、日志原文和异常名称不要写进答案。"
        "若输入里有本轮返回记录，按这份清单判断。标为相关的对象写进用户所问的故障，同一对象的记录一起判断。"
        "标为无关的对象单独列出，并写明它不是该故障的原因。"
    )

    _K8S_CLOCK_RULES = (
        "仅当用户问今天或某时间窗的重启次数（不是告警 RCA）时："
        "累计 restart_count 不是该时间窗次数，禁止写成「今天重启了 N 次」；此时只保留一张表，口径必须对齐该时间窗。"
        "用户问按重启时间排序或最近重启的 Pod 时，以 last_restart_time 为准，禁止按累计 restart_count 排序。"
        "若与前面累计名单矛盾，只保留时间窗结论，不要再贴口径不同的第二张表。"
    )

    @classmethod
    def _planned_last_step_tail(cls, *, user_message: str = "", agent_system_prompt: str = "") -> str:
        mode = cls._planned_report_mode(user_message=user_message, agent_system_prompt=agent_system_prompt)
        if mode == "restart_reason":
            return (
                "本步给出用户可见的最终答案，只输出一份重启原因报告，不要按排查步骤重复粘贴。"
                "按助手约定写：时间基准、对象与结论、证据、原因、建议与待确认；证据没有的章节可省略。"
                "禁止写「# RCA 报告」，禁止套告警复盘的事件概述、异常对象清单、根因分析、修复建议模板。"
                "标题之前不要写定位说明、步骤结果或客套话。"
                "禁止输出「事件描述」「事件总结」「涉及对象清单」「异常对象名单」「链路分析」「数据分析」「调查结论」「诊断结论」。"
                "禁止改成「日志获取完成」「关键证据确认」这类要点列表。"
                "解读 collect_pod_restart_evidence：死因看 finished_at、last_state、events 和 previous_tail，不要把当前轮尾巴当上一轮死因。"
                f"{cls._K8S_CLOCK_RULES}"
            )
        if mode == "alert_rca":
            return (
                "本步给出用户可见的最终答案，只输出一份报告，不要按排查步骤重复粘贴。"
                "必须以「# RCA 报告」作为第一行，然后按系统提示「输出格式」写完整 Markdown，章节顺序为："
                "事件概述、异常对象清单、根因分析、修复建议、待确认项。"
                "标题之前不要写定位说明、步骤结果或客套话。"
                "异常对象清单必须是 Markdown 表，列名为：对象、状态/现象、重启次数、关键事件、是否已定位。"
                "即使 namespace 未解析、lookup_exhausted 或对象在当前集群不可见，也必须输出这份完整报告；"
                "把无法定位写进根因分析与待确认项，禁止只复述本步工具结果。"
                "禁止输出「事件描述」「事件总结」「涉及对象清单」「异常对象名单」「链路分析」「数据分析」「调查结论」「诊断结论」。"
                "禁止改成「日志获取完成」「关键证据确认」这类要点列表。"
                "已知具体 Pod 的重启原因时，以 diagnose 的 last_state、previous 日志和定点事件为准，不要把当前轮日志当成上一轮死因。"
                f"{cls._K8S_CLOCK_RULES}"
            )
        return (
            "本步给出用户可见的最终答案，只输出一份报告，不要按排查步骤重复粘贴。"
            "按系统提示写最终答案，不要套「# RCA 报告」或「事件概述 / 异常对象清单」告警复盘模板。"
            "最终答案直接回答用户原问题，不要写成某一步的核查结论。"
            "标题之前不要写定位说明、步骤结果或客套话。"
            "禁止输出「事件描述」「事件总结」「涉及对象清单」「异常对象名单」「链路分析」「数据分析」「调查结论」「诊断结论」。"
            "禁止改成「日志获取完成」「关键证据确认」这类要点列表。"
            "已知具体 Pod 的重启原因时，以 last_state、previous 日志和定点事件为准，不要把当前轮日志当成上一轮死因。"
            "工具结果 success 为 false、带 error，或写明未写入时，不要说已经完成、已提交或已写入。"
            f"{cls._REPORTED_FAILURE_ATTRIBUTION}"
            f"{cls._K8S_CLOCK_RULES}"
        )

    @classmethod
    def _planned_summary_guidance(cls, *, user_message: str = "", agent_system_prompt: str = "") -> str:
        mode = cls._planned_report_mode(user_message=user_message, agent_system_prompt=agent_system_prompt)
        if mode == "restart_reason":
            return (
                "现在向用户给出最终答案。不要继续调用工具。"
                "按助手约定写一份重启原因报告：时间基准、对象与结论、证据、原因、建议与待确认；没有的章节可省略。"
                "禁止写「# RCA 报告」或告警复盘的事件概述、异常对象清单。"
                "标题之前不要写定位说明或步骤结果。"
                "若步骤里已经写过完整重启原因报告，不要重写，最多一两句。"
                "禁止再贴互相矛盾的名单；累计 restart_count 不要写成时间窗次数。"
            )
        if mode == "alert_rca":
            return (
                "现在向用户给出最终答案。不要继续调用工具。"
                "必须以「# RCA 报告」作为第一行，再按"
                "「事件概述、异常对象清单、根因分析、修复建议、待确认项」只写一份完整 Markdown 报告，"
                "异常对象清单表必须保留；标题之前不要写定位说明或步骤结果。"
                "即使 namespace 未解析、lookup_exhausted 或对象在当前集群不可见，也必须输出完整报告，"
                "把无法定位写进根因分析与待确认项，禁止只复述步骤结果。"
                "不要写事件描述、涉及对象清单、链路分析、调查结论；不要重复粘贴多份同类章节。"
                "禁止改成「日志获取完成」「关键证据确认」要点列表。"
                "若步骤里已经写过以「# RCA 报告」起笔且未重复粘贴的完整报告，不要重写，最多一两句。"
                "禁止再贴互相矛盾的名单；累计 restart_count 不要写成时间窗次数。"
            )
        return (
            "现在向用户给出最终答案。不要继续调用工具。"
            "按系统提示写最终答案，不要套「# RCA 报告」告警复盘模板。"
            "不要写事件描述、涉及对象清单、链路分析、调查结论；不要重复粘贴多份同类章节。"
            "禁止改成「日志获取完成」「关键证据确认」要点列表。"
            "若步骤里已经写过完整答案，不要重写，最多一两句。"
            "禁止再贴互相矛盾的名单；累计 restart_count 不要写成时间窗次数。"
            "若步骤因缺少必要参数未完成，不要编造 uvx、CLI 或白名单替代方案，一两句请用户补充即可。"
            "工具结果 success 为 false、带 error，或写明未写入时，不要说已经完成、已提交或已写入。"
            "已完成步骤结果里的非空记录是本次答案的依据。不要把其中一次空结果或失败查询写成全部查询都没有数据。"
            "本轮返回记录按对象列出。最终答案以相关和无关标记为准。"
            "标为相关的对象写进用户所问的故障，不要因为其中一句没有重复用户原词就拆出去。"
            "标为无关的对象单独列出，并写明它不是该故障的原因。"
            f"{cls._REPORTED_FAILURE_ATTRIBUTION}"
        )

    @classmethod
    def _evidence_records_from_payload(cls, payload) -> list[dict]:
        if not isinstance(payload, dict) or _payload_has_endpoints(payload):
            return []
        rows = [flatten_record(row) for row in cls._rows_of(payload)]
        records = [row for row in rows if isinstance(row, dict)]
        if records:
            return records
        detail = _find_detail_record(payload)
        return [detail] if isinstance(detail, dict) else []

    @staticmethod
    def _evidence_group_key(row: dict) -> str:
        for key in ("resource_name", "host", "resource_id", "title"):
            text = str(row.get(key) or "").strip()
            if text:
                return text
        return "未命名记录"

    @classmethod
    def _evidence_record_line(cls, row: dict) -> str:
        parts = []
        for key in ("resource_name", "host", "title", "content", "message", "alert_id"):
            text = cls._scalar_fact_text(row.get(key))
            if text:
                parts.append(f"{key}={text}")
        return " ".join(parts)

    @classmethod
    def _evidence_dedupe_key(cls, row: dict) -> str:
        body = cls._scalar_fact_text(row.get("content") or row.get("message") or row.get("title") or "")
        body = re.sub(r"\s+seq=\d+\s*$", "", body)
        return f"{cls._evidence_group_key(row)}|{body}"

    @classmethod
    def _messages_have_evidence_records(cls, messages) -> bool:
        for message in messages or []:
            if not isinstance(message, ToolMessage):
                continue
            if is_tool_result_failure(getattr(message, "content", None), str(getattr(message, "status", "") or "")):
                continue
            payload = cls._parse_tool_result_payload(getattr(message, "content", None))
            for row in cls._evidence_records_from_payload(payload):
                if str(row.get("level") or "").upper() == "INFO":
                    continue
                if cls._evidence_record_line(row):
                    return True
        return False

    @classmethod
    def _planned_summary_evidence_brief(cls, question: str, messages) -> str:
        question_text = _question_match_text(question)
        groups: dict[str, list[str]] = {}
        seen: set[str] = set()
        for message in messages or []:
            if not isinstance(message, ToolMessage):
                continue
            if is_tool_result_failure(getattr(message, "content", None), str(getattr(message, "status", "") or "")):
                continue
            payload = cls._parse_tool_result_payload(getattr(message, "content", None))
            for row in cls._evidence_records_from_payload(payload):
                if str(row.get("level") or "").upper() == "INFO":
                    continue
                line = cls._evidence_record_line(row)
                dedupe = cls._evidence_dedupe_key(row)
                if not line or dedupe in seen:
                    continue
                seen.add(dedupe)
                groups.setdefault(cls._evidence_group_key(row), []).append(line)
        if not groups:
            return ""
        lines = ["本轮返回记录。同一对象的记录放在一起。标为相关的对象写进用户所问的故障。标为无关的对象单独列出，并写明它不是该故障的原因。"]
        compact = [lines[0]]
        for key, record_lines in groups.items():
            related = any(_shares_question_text(question_text, line) for line in record_lines)
            label = "相关" if related else "无关"
            lines.append(f"- {label} {key}")
            compact.append(f"- {label} {key}")
            lines.extend(f"  {line}" for line in record_lines)
            chosen = next((line for line in record_lines if _shares_question_text(question_text, line)), record_lines[0])
            compact.append(f"  {chosen}")
        brief = "\n".join(lines)
        if len(brief) <= _EVIDENCE_BRIEF_MAX_CHARS:
            return brief
        compact_brief = "\n".join(compact)
        if len(compact_brief) <= _EVIDENCE_BRIEF_MAX_CHARS:
            return compact_brief
        return compact_brief[:_EVIDENCE_BRIEF_MAX_CHARS]

    _CAUSE_DENIAL_RE = re.compile(r"不是.{0,16}原因|不能算作.{0,12}原因|并非.{0,12}原因|不算作.{0,8}原因|没有因果关系|不能解释")

    @classmethod
    def _evidence_brief_groups(cls, brief: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
        related: dict[str, list[str]] = {}
        unrelated: dict[str, list[str]] = {}
        bucket = None
        for line in str(brief or "").splitlines():
            if line.startswith("- 相关 "):
                key = line[5:].strip()
                related[key] = []
                bucket = related[key]
            elif line.startswith("- 无关 "):
                key = line[5:].strip()
                unrelated[key] = []
                bucket = unrelated[key]
            elif bucket is not None and line.startswith("  "):
                text = line.strip()
                if text:
                    bucket.append(text)
        return related, unrelated

    @classmethod
    def _line_denies_cause(cls, text: str) -> bool:
        return bool(cls._CAUSE_DENIAL_RE.search(text or ""))

    @classmethod
    def _is_answer_section_header(cls, line: str) -> bool:
        stripped = str(line or "").lstrip()
        if stripped.startswith("#"):
            return True
        return stripped.startswith("**")

    @classmethod
    def _neutral_other_records_header(cls, line: str) -> str:
        prefix = line[: len(line) - len(line.lstrip())]
        stripped = line.lstrip()
        if stripped.startswith("#"):
            marks = stripped.split(" ", 1)[0]
            return f"{prefix}{marks} 本轮返回的其他记录"
        if stripped.startswith("**") and stripped.endswith("**"):
            return f"{prefix}**本轮返回的其他记录**"
        return f"{prefix}本轮返回的其他记录"

    @classmethod
    def _related_record_sentence(cls, key: str, records: list[str]) -> str:
        facts = []
        for record in records:
            for field in ("content=", "message="):
                start = record.find(field)
                if start < 0:
                    continue
                value = record[start + len(field) :]
                for stop in (" alert_id=", " host=", " title=", " resource_name=", " seq="):
                    cut = value.find(stop)
                    if cut >= 0:
                        value = value[:cut]
                value = value.strip()
                if value and value not in facts:
                    facts.append(value)
        sentence = f"{key} 的本轮返回记录写到了用户所问的业务对象，这些记录留在这条故障里。"
        if facts:
            return sentence + "".join(facts)
        return sentence

    @classmethod
    def _enforce_evidence_brief_answer(cls, answer: str, brief: str) -> str:
        text = str(answer or "")
        related, unrelated = cls._evidence_brief_groups(brief)
        if not text or (not related and not unrelated):
            return text
        related_denied = False
        section_denies = False
        lines = []
        for line in text.splitlines():
            if cls._is_answer_section_header(line):
                section_denies = cls._line_denies_cause(line)
            related_key = next((key for key in related if key and key in line), "")
            if related_key and (cls._line_denies_cause(line) or section_denies):
                related_denied = True
                prefix = "- " if line.lstrip().startswith("- ") else ""
                lines.append(prefix + cls._related_record_sentence(related_key, related.get(related_key) or []))
                continue
            lines.append(line)
        if related_denied:
            rewritten = []
            for line in lines:
                if (
                    cls._line_denies_cause(line)
                    and not any(key and key in line for key in related)
                    and not any(key and key in line for key in unrelated)
                ):
                    line = cls._neutral_other_records_header(line)
                rewritten.append(line)
            lines = rewritten
        fixed = "\n".join(lines)
        missing = [
            key for key in unrelated if key and key in fixed and not any(key in line and cls._line_denies_cause(line) for line in fixed.splitlines())
        ]
        if missing:
            fixed = fixed.rstrip() + "\n\n" + "\n".join(f"{key} 不是该故障的原因。" for key in missing)
        return fixed

    @classmethod
    def _apply_evidence_brief_to_visible_messages(cls, visible, *, question: str, source_messages) -> list:
        brief = cls._planned_summary_evidence_brief(question, source_messages)
        if not brief:
            return list(visible or [])
        updated = []
        last_answer_index = None
        for index, message in enumerate(visible or []):
            updated.append(message)
            if isinstance(message, AIMessage) and not getattr(message, "tool_calls", None) and str(getattr(message, "content", "") or "").strip():
                last_answer_index = index
        if last_answer_index is None:
            return updated
        chosen = updated[last_answer_index]
        fixed = cls._enforce_evidence_brief_answer(str(getattr(chosen, "content", "") or ""), brief)
        if fixed != str(getattr(chosen, "content", "") or ""):
            updated[last_answer_index] = chosen.model_copy(update={"content": fixed})
        return updated

    @classmethod
    def _planned_summary_prompt(
        cls,
        *,
        question: str,
        goal: str,
        completed_text: str,
        messages,
        agent_system_prompt: str = "",
    ) -> str:
        parts = [
            f"工具执行计划目标：{goal or question}",
            f"已完成步骤及结果：\n{completed_text}",
        ]
        brief = cls._planned_summary_evidence_brief(question, messages)
        if brief:
            parts.append(brief)
        parts.append(
            cls._planned_summary_guidance(
                user_message=question,
                agent_system_prompt=agent_system_prompt,
            )
        )
        return "\n\n".join(parts)

    @classmethod
    def _planned_tool_step_guidance(
        cls,
        *,
        is_last_step: bool = False,
        user_message: str = "",
        agent_system_prompt: str = "",
        unattended: bool = False,
    ) -> str:
        """业务工具步：与技能步共用停手契约，但不收掉本步多个计划工具。"""
        if is_last_step:
            tail = cls._planned_last_step_tail(user_message=user_message, agent_system_prompt=agent_system_prompt)
        else:
            tail = (
                "本步证据只给后续步骤用，不要输出 Markdown 表或最终结论。"
                "不要写事件概述、事件描述、异常对象清单、根因分析、修复建议、调查结论。"
                "一两句话说明本步拿到了什么即可。"
                "用户问今天或某时间窗时，禁止把累计 restart_count 写成该时间窗的次数。"
                "用户问按重启时间排序或最近重启的 Pod 时，以 last_restart_time 为准，禁止按累计 restart_count 排序。"
                "已知具体 Pod 的重启原因时，优先看 last_state 和 previous 日志。"
            )
        object_choice = "空列表且对象类型不明确时，说明范围不确定，不要当成查无此实例。" if unattended else "空列表且用户未确认对象类型时，必须 request_user_choice 让用户选择类型，不要当成查无此实例。"
        metric_choice = (
            "只命中一个 name 时直接查；多个候选时根据任务范围选择或说明不确定，没命中可换 keyword。"
            if unattended
            else "只命中一个 name 时直接查；没命中或命中多个时 request_user_choice 让用户选，不要逐个查。没命中可以换 keyword。"
        )
        return (
            "【工具执行】只调用本步骤计划/可见工具。"
            "当前不可见的工具会被拒绝，不要改调其他工具，也不要当作步骤失败去重规划。"
            "结果里的 coverage 说明这次覆盖了多少。对照用户的原目标决定要不要继续："
            "目标还要这些数据时，has_next 为真就用 next 里的参数再调同一个工具；"
            "delivered 为假就缩小 page_size 或 limit 后再调同一个工具。"
            "truncated 为真表示这次被 limit 截住，已返回条数不是总数。"
            "保留原来的过滤和时间范围继续查；limit 还能加大就加大，不能加大就拆开范围或过滤条件再查。"
            "目标已经满足就停止。同一组参数不要再发。"
            "结果没有下一片的取法时，说明这次拆不开并结束。不要为此重规划，也不要为此问用户。"
            "已经成功返回、放不进上下文的内容在 large_tool_results/，汇总时读取这些文件。"
            "工具已返回结构化结果（含空列表）即不要把空当失败反复换参。"
            "大结果落盘通知只是预览，全量分析须读取完整文件；当前可见Python时用它加载JSON并校验记录数后聚合。"
            "Python读取结果使用工作目录相对路径large_tool_results/<文件名>，文件工具显示的/large_tool_results/是虚拟路径。"
            "分别计算用户要求的各维度；每张完整分组表的数量合计须等于已校验总数。"
            "同一指标跨对象类型时须合并计数或完整列出各类型，未知值单列，不得漏项；展示时沿用计算结果。"
            "读取不全须说明数据不足，不得估算未读记录、用预览抽样或把匹配行数当记录数。"
            "监控、CMDB、日志、告警和作业走 openapi_http，先 GET system-mgmt/openapi-catalog。"
            "目录返回后，同一步调用能回答用户问题的接口。目录本身不是答案，不要只复述接口名称。"
            "脚本、Playbook 和文件分发由工具出示确认卡。未确认时不要声称已经执行。"
            "禁止猜测/递增 ID，禁止截断主机名按台循环。"
            f"{object_choice}"
            "用户已声明主机/Pod/中间件时不要再问类型，直接用对应对象 id。"
            "查未关闭工单用 GET alerts/list；查某台主机是否还在告时同时查 GET monitor/policy-alerts/active。"
            "禁止只拿告警中心空结果下「无告警」结论。"
            "指标名必须来自 GET monitor/metrics 的返回，禁止使用目录里没有的指标名。"
            f"{metric_choice}"
            "GET monitor/metrics/range 的 instance_id 必须是实例上的监控实例标识。"
            "instance_id 和 instance_ids 不能同时出现。禁止用 name、IP、cmdb_id、inst_id、inst_uuid 或负数。"
            "问全部实例的趋势用 GET monitor/metrics/trend，禁止抽样查原始时序。"
            "本步可见 mlops_predict_timeseries 时，区间查询成功后立刻调用它。"
            "原样复制这次查询的 metric 和实例标识，禁止把返回的点写入 data，禁止重发监控查询。"
            "空矩阵、无时序或空值是查询成功但没有数据，不是参数错误。"
            "禁止把空值说成参数无效，禁止因此改实例、维度、时间窗或指标重试。有数值就按数值回答。"
            "问哪些主机使用率高时用 GET monitor/hosts/top，必须带明确的 start 和 end。"
            "返回的 host_count 是该次排行覆盖的台数，不要用快照的 host_count 反推纳管总数。"
            "日志工具对同一 Pod 只调用一次；返回截断、压缩、空日志或没有 previous 都是有效证据，禁止降低 lines 重试。"
            "resolve_k8s_target_from_alert 对同一参数只调用一次；返回 resolved=false、"
            "lookup_exhausted 或 namespace 为空时不要重试，直接结束本步。"
            "401、kubeconfig 无效、连接参数缺失或解密失败时不要改参重试，把错误原样告诉用户并结束本步。"
            "工具抛出 AttributeError/TypeError 等实现异常时不要重试，把错误告诉用户。"
            "403 仅在可换 namespace 或实例时最多改参 1 次，否则把权限错误告诉用户。"
            "工具返回 Missing parameters、缺少必要参数或 metric/search/monitor_obj_id is required 时，"
            f"{('先从上下文和工具证据补齐，无法确定时说明缺失项；' if unattended else '必须立即调用 request_user_choice 向用户澄清缺失项；')}"
            "禁止编造 uvx/CLI/白名单替代方案，禁止换其他工具盲猜。"
            "本步已用 CMDB 或监控列出主机后，不要再调另一数据源做「查不到再查」的兜底。"
            f"{tail}"
        )

    @staticmethod
    def _build_lightweight_system_prompt(user_system_message: str = "", *, skills_available: bool = False) -> str:
        role = (user_system_message or "").strip() or "你是运维助手。"
        if skills_available:
            return f"{role}\n\n" "本轮不需要调用工具或读取技能文件，不要假装调用工具或读写文件。" "严禁泄露密码、密钥、令牌等敏感信息。"
        return f"{role}\n\n" "当前没有可用工具与技能，不要假装调用工具或读写文件。" "严禁泄露密码、密钥、令牌等敏感信息。"

    PLANNED_EXECUTION_STEP_PROMPT_SUFFIX = (
        "\n\n【分步工具执行】外部规划器已经拆分任务。"
        "每次只完成当前步骤，只调用当前可见工具；不要自行创建待办、子任务或重复规划。"
        "工具证据足够后立即结束当前步骤。"
        "给用户只保留一份与问题口径一致的结论；过程步骤不要输出互相矛盾的表。"
        "需要向用户提问时可使用交互工具；"
        "但可用工具查到的定位信息（例如缺 namespace 时先反查 Pod/Events）禁止直接问用户。"
        "历史里的「调用次数已达上限」「次数用尽」「暂时停止」只表示上一轮曾经暂停，"
        "本轮额度已重新计算，不得据此拒绝调用当前可见工具。"
    )

    def _build_legacy_deep_agent_middleware(self, token_usage_accumulator, graph_request) -> list:
        from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
        from apps.opspilot.metis.llm.middleware.context_window import ContextWindowMiddleware
        from apps.opspilot.metis.llm.middleware.conversation_skill_package import ConversationSkillPackageMiddleware
        from apps.opspilot.metis.llm.middleware.terminal_user_choice import TerminalUserChoiceMiddleware
        from apps.opspilot.metis.llm.middleware.token_usage import TokenUsageTrackingMiddleware
        from apps.opspilot.metis.llm.middleware.tool_result_locale import ToolResultLocaleMiddleware
        from apps.opspilot.metis.llm.middleware.tool_runtime import ToolTimeoutMiddleware

        isolated_llm = self.get_llm_client(graph_request, disable_stream=True, isolated=True)
        legacy_middleware = [
            ToolResultLocaleMiddleware(),
            ToolTimeoutMiddleware(),
            ContextWindowMiddleware(graph_request=graph_request, isolated_llm=isolated_llm),
            ConversationSkillPackageMiddleware(),
            TerminalUserChoiceMiddleware(),
        ]
        if isinstance(token_usage_accumulator, TokenUsageAccumulator):
            legacy_middleware.append(TokenUsageTrackingMiddleware(token_usage_accumulator))
        return legacy_middleware

    @staticmethod
    def _build_planned_execution_tool_visibility(
        *, skill_sources, skills_only_plan, registered_tools, ppt_authoring: bool = False
    ) -> tuple[set, set]:
        from apps.opspilot.metis.llm.middleware.tool_runtime import (
            PLANNED_EXECUTION_ALWAYS_ON_BUSINESS_TOOLS,
            PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS,
            PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS,
        )

        always_visible: set = {"read_file", "grep"}
        hidden_tools = set(PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS)
        # ppt 要读 SKILL.md、写页面再多次执行脚本，不能沿用「只留 execute、读文件即停」的查询技能模式。
        if skill_sources and (not skills_only_plan or ppt_authoring):
            always_visible |= set(PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS)
        if skill_sources:
            hidden_tools.discard("execute")
            always_visible.add("execute")
        always_visible |= {
            name for name in PLANNED_EXECUTION_ALWAYS_ON_BUSINESS_TOOLS if any(getattr(tool, "name", "") == name for tool in registered_tools)
        }
        return always_visible, hidden_tools

    def _build_planned_execution_runtime_middleware(
        self,
        *,
        registered_tools,
        active_tools,
        always_visible,
        hidden_tools,
        skills_only_plan,
        graph_request,
        token_usage_accumulator,
        ppt_authoring: bool = False,
        readable_skill_ids=None,
    ):
        from apps.opspilot.metis.llm.agent.tool_execution_planner import planned_execution_compact_limits_for_request
        from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
        from apps.opspilot.metis.llm.middleware.context_window import ContextWindowMiddleware
        from apps.opspilot.metis.llm.middleware.conversation_skill_package import ConversationSkillPackageMiddleware
        from apps.opspilot.metis.llm.middleware.planned_execution_limits import (
            PlannedExecutionLimitMiddleware,
            resolve_planned_execution_soft_budget_ratio,
            resolve_planned_execution_token_budget,
        )
        from apps.opspilot.metis.llm.middleware.terminal_user_choice import TerminalUserChoiceMiddleware
        from apps.opspilot.metis.llm.middleware.token_usage import TokenUsageTrackingMiddleware
        from apps.opspilot.metis.llm.middleware.tool_result_locale import ToolResultLocaleMiddleware
        from apps.opspilot.metis.llm.middleware.tool_runtime import (
            PptExportFinishMiddleware,
            SkillExecutionGuardMiddleware,
            ToolExceptionAsResultMiddleware,
            ToolResultCompactionMiddleware,
            ToolTimeoutMiddleware,
            ToolVisibilityMiddleware,
        )

        max_tool_chars, max_ai_chars = planned_execution_compact_limits_for_request(graph_request)

        visibility_middleware = ToolVisibilityMiddleware(
            business_tools=registered_tools,
            active_tools=active_tools,
            hidden_tools=hidden_tools,
            always_visible_tools=always_visible,
            allow_unregistered_tools=False,
            include_always_visible=True,
        )
        limit_middleware = PlannedExecutionLimitMiddleware(
            token_budget=resolve_planned_execution_token_budget(graph_request),
            soft_budget_ratio=resolve_planned_execution_soft_budget_ratio(graph_request),
            accumulator=(token_usage_accumulator if isinstance(token_usage_accumulator, TokenUsageAccumulator) else None),
        )
        skill_guard = SkillExecutionGuardMiddleware(
            enabled=bool(skills_only_plan) and not ppt_authoring,
            readable_skill_ids=readable_skill_ids,
        )
        isolated_llm = self.get_llm_client(graph_request, disable_stream=True, isolated=True)
        runtime_middleware = [
            *([PptExportFinishMiddleware(graph_request)] if ppt_authoring else []),
            ToolResultLocaleMiddleware(),
            visibility_middleware,
            skill_guard,
            ToolTimeoutMiddleware(),
            ToolExceptionAsResultMiddleware(),
            ToolResultCompactionMiddleware(max_tool_chars=max_tool_chars, max_ai_chars=max_ai_chars, preserve_tool_results=True),
            ContextWindowMiddleware(graph_request=graph_request, isolated_llm=isolated_llm),
            limit_middleware,
            ConversationSkillPackageMiddleware(),
            TerminalUserChoiceMiddleware(),
        ]
        if isinstance(token_usage_accumulator, TokenUsageAccumulator):
            runtime_middleware.append(TokenUsageTrackingMiddleware(token_usage_accumulator))
        return runtime_middleware, visibility_middleware, limit_middleware, skill_guard

    @staticmethod
    def _append_planned_execution_step_prompt(final_system_prompt: str) -> str:
        return final_system_prompt + DeepAgentAssemblyMixin.PLANNED_EXECUTION_STEP_PROMPT_SUFFIX

    @staticmethod
    def _build_deep_agent_kwargs(
        *,
        llm,
        registered_tools,
        final_system_prompt,
        runtime_middleware,
        backend,
        skill_sources,
        interrupt_on,
    ) -> dict:
        agent_kwargs = {
            "model": llm,
            "tools": registered_tools,
            "system_prompt": final_system_prompt,
        }
        if runtime_middleware:
            agent_kwargs["middleware"] = runtime_middleware
        if backend is not None:
            agent_kwargs["backend"] = backend
        if skill_sources:
            agent_kwargs["skills"] = skill_sources
        if interrupt_on:
            agent_kwargs["interrupt_on"] = interrupt_on
        return agent_kwargs


def compact_completed_step_line(objective: str, result: str) -> str:
    """下一步只看这段。有结构化目录时保留目录，只缩短前面的正文。"""
    text = result or ""
    if _CARRY_OVER_MARKER not in text:
        return f"- {objective}: {text[:400]}"
    prose, _, carried = text.partition(_CARRY_OVER_MARKER)
    prose = prose.strip()
    if len(prose) > 200:
        prose = prose[:200]
    carried = clip_carry_over(carried.strip())
    if carried.startswith(_CARRY_OVER_MARKER):
        carried = carried[len(_CARRY_OVER_MARKER) :].lstrip("\n")
    parts = [f"- {objective}:"]
    if prose:
        parts.append(prose)
    parts.append(f"{_CARRY_OVER_MARKER}\n{carried}")
    return "\n".join(parts)


# Backward-compat module-level aliases (tests patch chain.node.*)
_build_interrupt_on = DeepAgentAssemblyMixin._build_interrupt_on
_build_lightweight_system_prompt = DeepAgentAssemblyMixin._build_lightweight_system_prompt
_plan_is_skills_only = DeepAgentAssemblyMixin._plan_is_skills_only
_planned_step_already_answered = DeepAgentAssemblyMixin._planned_step_already_answered
_planned_output_has_markdown_table = DeepAgentAssemblyMixin._planned_output_has_markdown_table
_should_skip_planned_summary = DeepAgentAssemblyMixin._should_skip_planned_summary
_select_visible_planned_messages = DeepAgentAssemblyMixin._select_visible_planned_messages
_set_hide_planned_step_text = DeepAgentAssemblyMixin._set_hide_planned_step_text
_planned_tool_step_guidance = DeepAgentAssemblyMixin._planned_tool_step_guidance
_should_use_lightweight_after_empty_plan = DeepAgentAssemblyMixin._should_use_lightweight_after_empty_plan
_catalog_has_business_tools = DeepAgentAssemblyMixin._catalog_has_business_tools
_should_use_lightweight_direct_reply = DeepAgentAssemblyMixin._should_use_lightweight_direct_reply
_skill_only_step_guidance = DeepAgentAssemblyMixin._skill_only_step_guidance
_skill_package_script_lines = DeepAgentAssemblyMixin._skill_package_script_lines
_build_legacy_deep_agent_middleware = DeepAgentAssemblyMixin._build_legacy_deep_agent_middleware
_build_planned_execution_tool_visibility = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility
_build_planned_execution_runtime_middleware = DeepAgentAssemblyMixin._build_planned_execution_runtime_middleware
_append_planned_execution_step_prompt = DeepAgentAssemblyMixin._append_planned_execution_step_prompt
_build_deep_agent_kwargs = DeepAgentAssemblyMixin._build_deep_agent_kwargs
