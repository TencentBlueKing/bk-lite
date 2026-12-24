"""运营分析仪表盘方案的检索摘要与确定性校验。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from apps.core.logger import operation_analysis_logger as logger
from apps.operation_analysis.services.dashboard_editor_catalog import ICON_SIZES as _ICON_SIZES
from apps.operation_analysis.services.dashboard_editor_catalog import REFRESH_MS as _REFRESH_MS
from apps.operation_analysis.services.dashboard_editor_catalog import SCALAR_METHODS as _SCALAR_METHODS
from apps.operation_analysis.services.dashboard_editor_catalog import SCENE_CHART_TYPES, grid_columns, load_widget_capabilities, widget_chart_types
from apps.operation_analysis.services.dashboard_editor_catalog import widget_specs as catalog_widget_specs

# 测试和大屏工具从本模块导入该函数，这里显式保留这个再导出。
load_widget_capabilities = load_widget_capabilities

AI_CHART_TYPES = widget_chart_types()

SCHEMA_VERSION = "1.0"

_DOMAIN_ALIASES = {
    "cmdb": ("cmdb", "资产"),
    "告警": ("告警", "alarm", "alert", "alerts"),
    "日志": ("日志", "log", "logs"),
    "监控": ("监控", "monitor", "monitoring"),
}
_GENERIC_QUERY_TOKENS = frozenset(
    {
        "帮我",
        "搭建",
        "创建",
        "新建",
        "一个",
        "情况",
        "概览",
        "总览",
        "预览",
        "数据",
        "仪表",
        "表盘",
        "看板",
        "大屏",
        "展示",
        "查看",
        "统计",
        "分析",
        "总数",
        "数量",
        "总量",
    }
)
_OVERVIEW_TERMS = ("概览", "总览", "概况", "整体", "overview", "summary")
_ANALYSIS_SUBJECT_RE = re.compile(r"(?P<subject>[一-鿿A-Za-z0-9_]{1,24}?)(?:分布|占比|比例|构成)$")


def _field_name(item: dict) -> str:
    return str(item.get("key") or item.get("name") or "").strip()


def _fields(source: dict) -> list[dict]:
    schema = source.get("field_schema") or []
    fields = []
    for item in schema:
        if not isinstance(item, dict):
            continue
        name = _field_name(item)
        if not name:
            continue
        title = str(item.get("title") or "").strip()
        description = str(item.get("description") or item.get("desc") or "").strip()
        field = {
            "name": name,
            "type": item.get("value_type") or item.get("type") or "",
            "desc": description or title,
        }
        if title:
            field["title"] = title
        fields.append(field)
    return fields


def _public_input_config(param: dict) -> dict | None:
    config = param.get("inputConfig")
    if not isinstance(config, dict) or not config.get("control"):
        return None
    public = {"control": config.get("control")}
    if "multiple" in config:
        public["multiple"] = bool(config.get("multiple"))
    source = config.get("optionsSource")
    if isinstance(source, dict) and source.get("type"):
        public["optionsSource"] = {
            key: source.get(key) for key in ("type", "sourceId", "sourceRef", "valueField", "labelField", "staticItems") if key in source
        }
        refs = _upstream_refs(source)
        if refs:
            public["optionsSource"]["queryParams"] = {key: {"ref": ref} for key, ref in refs.items()}
    return public


def _params(source: dict) -> list[dict]:
    params = source.get("params") or []
    summarized = []
    for item in params:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        summarized.append({**item, "inputConfig": _public_input_config(item)})
    return summarized


def displayable_query(source: dict) -> str:
    """给模型和用户看的查询正文。凭据先按手建回显打码，超长查询再截断。"""
    from apps.operation_analysis.serializers.datasource_serializers import redact_sensitive_config

    source_type = str(source.get("source_type") or "")
    query_config = redact_sensitive_config(source.get("query_config") if isinstance(source.get("query_config"), dict) else {})
    params = source.get("params") if isinstance(source.get("params"), list) else []
    overrides = source.get("connection_overrides") if isinstance(source.get("connection_overrides"), dict) else {}
    text = ""
    if source_type == "prometheus":
        for param in params:
            if isinstance(param, dict) and param.get("name") == "query" and param.get("value") not in (None, ""):
                text = str(param.get("value"))
                break
        if not text:
            text = str(query_config.get("query") or "")
    elif source_type in {"mysql", "postgresql"}:
        text = str(query_config.get("sql") or "")
    elif source_type == "elasticsearch":
        body = query_config.get("body")
        text = json.dumps(body, ensure_ascii=False, sort_keys=True) if isinstance(body, (dict, list)) else ""
    elif source_type == "rest_api":
        text = str(overrides.get("path") or "")
    elif source_type == "nats":
        text = str(source.get("rest_api") or "")
    elif source_type == "excel":
        text = str(query_config.get("sheet_name") or "")
    text = " ".join(text.split())
    if len(text) > 500:
        text = text[:500]
    return text


def _is_ai_chart_type(value) -> bool:
    return isinstance(value, str) and value in AI_CHART_TYPES


def brief_from_source(source: dict, *, bindable: bool = False) -> dict | None:
    """声明不足的数据源不进入推荐。bindable 时仍可按编号绑定，选项数据源可以没有图表类型。"""
    fields = _fields(source)
    chart_types = [item for item in (source.get("chart_type") or []) if item in AI_CHART_TYPES]
    field_names = {item["name"] for item in fields}
    option_ready = len(field_names) >= 2
    if not chart_types and not option_ready:
        return None
    undeclared = bool(chart_types) and not fields and not set(chart_types) & {"line", "bar"}
    if undeclared and not bindable:
        return None
    brief = {
        "id": source.get("id"),
        "name": source.get("name") or "",
        "desc": source.get("desc") or "",
        "tags": source.get("tags") or [],
        "chart_type": chart_types,
        "params": [
            {
                "name": item.get("name"),
                "alias_name": item.get("alias_name") or item.get("name"),
                "type": item.get("type") or "string",
                "filterType": item.get("filterType") or "params",
                "required": bool(item.get("required")),
                "default": item.get("value", item.get("default")),
                **({"desc": item.get("desc").strip()} if isinstance(item.get("desc"), str) and item.get("desc").strip() else {}),
                **({"inputConfig": item.get("inputConfig")} if item.get("inputConfig") else {}),
            }
            for item in _params(source)
        ],
        "fields": fields,
        "option_ready": option_ready,
        **({"rest_api": str(source.get("rest_api")).strip()} if str(source.get("rest_api") or "").strip() else {}),
        **({"namespaces": list(source.get("namespaces"))} if source.get("namespaces") else {}),
    }
    query = displayable_query(source)
    if query:
        brief["query"] = query
    address = _address_without_userinfo(source.get("address") or "")
    if address:
        brief["address"] = address
    index = _brief_index(source)
    if index:
        brief["index"] = index
    if undeclared:
        brief["recommendable"] = False
    return brief


def _address_without_userinfo(value) -> str:
    text = str(value or "").strip().rstrip("/")
    if "://" not in text or "@" not in text.split("://", 1)[1]:
        return text
    scheme, rest = text.split("://", 1)
    return f"{scheme}://{rest.split('@', 1)[1]}"


def _brief_index(source: dict) -> str:
    explicit = str(source.get("index") or "").strip()
    if explicit:
        return explicit
    if str(source.get("source_type") or "") != "elasticsearch":
        return ""
    overrides = source.get("connection_overrides") if isinstance(source.get("connection_overrides"), dict) else {}
    query_config = source.get("query_config") if isinstance(source.get("query_config"), dict) else {}
    return str(overrides.get("index") or query_config.get("index") or "").strip()


def _tokens(text: str) -> set[str]:
    folded = str(text or "").lower()
    parts: list[str] = []
    for token in folded.replace("，", " ").replace(",", " ").replace("、", " ").split():
        if not token:
            continue
        parts.append(token)
        cjk = "".join(char for char in token if "\u4e00" <= char <= "\u9fff")
        if len(cjk) >= 2:
            parts.extend(cjk[index : index + 2] for index in range(len(cjk) - 1))
        latin = []
        buffer: list[str] = []
        for char in token:
            if char.isascii() and char.isalnum():
                buffer.append(char)
                continue
            if buffer:
                latin.append("".join(buffer))
                buffer = []
        if buffer:
            latin.append("".join(buffer))
        parts.extend(latin)
    return {part for part in parts if part}


def _contains_term(text: str, term: str) -> bool:
    folded = str(text or "").casefold()
    value = str(term or "").casefold().strip()
    if not value:
        return False
    if value.isascii():
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(value)}(?![a-z0-9_])", folded))
    return value in folded


def _canonical_tag(tag: object) -> str:
    return str(tag or "").casefold().strip()


def _domain_terms(tag: str) -> set[str]:
    """标签和问句可以互相反查。库里的「监控」和问句里的 monitor 算同一个领域。"""
    canonical = _canonical_tag(tag)
    for key, aliases in _DOMAIN_ALIASES.items():
        group = {_canonical_tag(key), *(_canonical_tag(item) for item in aliases)}
        if canonical in group:
            return group
    return {canonical}


_REQUIREMENT_TEXT_KEYS = ("text", "chartType", "description", "metric", "dimension")
_REQUIREMENT_CONTROL_KEYS = frozenset({*_REQUIREMENT_TEXT_KEYS, "purpose", "analysisType", "domain"})


def _extra_requirement_text(requirement: dict) -> str:
    """模型常把名称写在 keyword、name、intent，不写 text。这些字符串同样参与检索。"""
    parts: list[str] = []
    for key, value in requirement.items():
        if key in _REQUIREMENT_CONTROL_KEYS:
            continue
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(item) for item in value if isinstance(item, str))
    return " ".join(part for part in parts if part.strip())


def _requirement_query(requirement: dict) -> str:
    base = " ".join(str(requirement.get(key) or "") for key in _REQUIREMENT_TEXT_KEYS)
    extra = _extra_requirement_text(requirement)
    return f"{base} {extra}".strip()


def _requested_domains(requirement: dict, briefs: list[dict]) -> set[str]:
    """Resolve the requested semantic domain from catalog tags, not datasource names.

    A model-proposed domain is only used when the user's requirement text does not
    itself identify a catalog domain. This keeps the LLM at the intent seam while
    the datasource catalog remains authoritative.
    """
    query = " ".join(str(requirement.get(key) or "") for key in ("text", "description", "metric", "dimension"))
    extra = _extra_requirement_text(requirement)
    if extra:
        query = f"{query} {extra}"
    catalog_tags = {
        canonical for brief in briefs if isinstance(brief, dict) for tag in (brief.get("tags") or []) if (canonical := _canonical_tag(tag))
    }
    inferred = {tag for tag in catalog_tags if any(_contains_term(query, term) for term in _domain_terms(tag))}
    if inferred:
        return inferred
    proposed = requirement.get("domain")
    values = proposed if isinstance(proposed, list) else [proposed]
    return {tag for tag in catalog_tags if any(_canonical_tag(value) in _domain_terms(tag) for value in values if value)}


def _is_overview(requirement: dict) -> bool:
    if str(requirement.get("analysisType") or "").casefold() == "overview":
        return True
    text = " ".join(str(requirement.get(key) or "") for key in ("text", "description"))
    return any(_contains_term(text, term) for term in _OVERVIEW_TERMS)


def _brief_search_text(brief: dict) -> tuple[str, str, str, str]:
    name = str(brief.get("name") or "").casefold()
    tags = " ".join(_canonical_tag(item) for item in (brief.get("tags") or []))
    field_names = " ".join(
        f"{item.get('name') or ''} {item.get('title') or ''} {item.get('desc') or ''}"
        for item in (brief.get("fields") or [])
        if isinstance(item, dict)
    ).casefold()
    body = " ".join(
        [
            str(brief.get("desc") or ""),
            str(brief.get("rest_api") or ""),
            str(brief.get("query") or ""),
            " ".join(f"{item.get('alias_name') or ''} {item.get('desc') or ''}" for item in (brief.get("params") or []) if isinstance(item, dict)),
            " ".join(str(item) for item in (brief.get("chart_type") or [])),
        ]
    ).casefold()
    return name, tags, field_names, body


def _mentioned_namespace_labels(utterance: str, briefs: list[dict]) -> set[str]:
    """原话里出现的命名空间名称或编码。较短的名称被更长的名称盖住，避免「命名空间」误中「默认命名空间」。"""
    text = str(utterance or "")
    found = set()
    for brief in briefs:
        if not isinstance(brief, dict):
            continue
        for label in brief.get("namespaces") or []:
            name = str(label or "").strip()
            if name and name in text:
                found.add(name)
    return {name for name in found if not any(name != other and name in other for other in found)}


def _interface_pins(briefs: list[dict], utterance: str, chart_types: set[str] | None) -> list[dict]:
    """用户点名的接口必须留下，不能被每项 5 条上限挤掉。原话点了命名空间时只留这个空间。"""
    text = str(utterance or "")
    if not text.strip():
        return []
    labels = _mentioned_namespace_labels(text, briefs)
    named = {str(brief.get("rest_api") or "").strip() for brief in briefs if isinstance(brief, dict)}
    named = {api for api in named if api and api in text}
    named = {api for api in named if not any(api != other and api in other for other in named)}
    pins = []
    seen = set()
    for brief in briefs:
        if not isinstance(brief, dict):
            continue
        api = str(brief.get("rest_api") or "").strip()
        if api not in named:
            continue
        if chart_types and not chart_types.intersection(brief.get("chart_type") or []):
            continue
        if labels:
            own = {str(item or "").strip() for item in (brief.get("namespaces") or [])}
            if not own & labels:
                continue
        source_id = brief.get("id")
        if source_id in seen:
            continue
        seen.add(source_id)
        pins.append(brief)
    pins.sort(key=lambda item: item.get("id") or 0)
    return pins


def _requested_subject_tokens(requirement: dict, requested_domains: set[str]) -> set[str]:
    """只对用户明说的分析维度做强校验。

    领域标签只能证明「是告警数据」，不能证明「告警类型」可以用
    「告警状态」替代。宽泛的领域请求没有维度时仍允许领域召回。
    """
    explicit = " ".join(str(requirement.get(key) or "") for key in ("dimension", "metric")).strip()
    text = str(requirement.get("text") or requirement.get("description") or "").strip()
    matched = _ANALYSIS_SUBJECT_RE.search(text)
    if str(requirement.get("analysisType") or "").casefold() != "distribution" and not matched:
        return set()
    subject = explicit or (matched.group("subject") if matched else "")
    if not subject:
        return set()
    for domain in requested_domains:
        for term in sorted(_domain_terms(domain), key=len, reverse=True):
            subject = re.sub(re.escape(term), "", subject, flags=re.I)
    subject = re.sub(r"^(?:当前|活跃|全部|按)", "", subject).strip()
    return _tokens(subject)


def _chart_family(chart_types) -> str:
    types = set(chart_types or [])
    if types & {"line", "bar", "area"}:
        return "trend"
    if "pie" in types:
        return "share"
    if "multiValue" in types:
        return "multi"
    if types & {"table", "topN"}:
        return "table"
    if "gauge" in types:
        return "gauge"
    return "single"


def _prefer_chart_families(ranked: list[tuple], limit: int) -> list[dict]:
    """概览先保留最相关的源，再补上趋势、占比、表格，避免目录里只剩单值。"""
    remaining = list(ranked)
    picked: list[dict] = []
    families: set[str] = set()
    while remaining and len(picked) < limit:
        choice = 0
        if len(picked) >= 2:
            missing = {"trend", "share", "table"} - families
            if missing:
                for index, (_, brief) in enumerate(remaining):
                    if _chart_family(brief.get("chart_type")) in missing:
                        choice = index
                        break
        _, brief = remaining.pop(choice)
        families.add(_chart_family(brief.get("chart_type")))
        picked.append(brief)
    return picked


_OVERLAY_CHART_REQUESTS = frozenset({"composedlinebar", "overlay", "composed"})


def _accepted_chart_types(raw) -> set[str] | None:
    """把模型写的图表类型收成数据源声明过的类型。认不出就不按图表过滤。

    折线和柱状叠在一张图上不是数据源要单独声明的类型，按 line 或 bar 收。
    """
    values = raw if isinstance(raw, list) else [raw]
    accepted: set[str] = set()
    known = {chart.casefold(): chart for chart in AI_CHART_TYPES}
    for item in values:
        text = str(item or "").strip()
        if not text:
            continue
        folded = text.casefold()
        if folded in _OVERLAY_CHART_REQUESTS or "叠加" in text:
            accepted.update({"line", "bar"})
            if folded in _OVERLAY_CHART_REQUESTS:
                continue
        canonical = known.get(folded)
        if canonical and canonical != "composedLineBar":
            accepted.add(canonical)
            continue
        for alias, chart in _CHART_ALIASES:
            if alias and alias in text:
                accepted.add(chart)
    return accepted or None


def _demand_profile(text: str) -> dict:
    """从一项需求判断计数、分布、增长，不把来源名称写死。"""
    compact = str(text or "")
    return {
        "count": bool(re.search(r"总数|数量|计数|多少", compact)) and not re.search(r"分布|占比|构成", compact),
        "distribution": bool(re.search(r"分布|占比|构成", compact)),
        "grouped": bool(re.search(r"各|业务|分类|分组", compact)),
        "relation": bool(re.search(r"关联|一跳", compact)),
        "growth": bool(re.search(r"增长|新增|净增", compact)),
        "trend": bool(re.search(r"趋势|走势", compact)),
        "cost": bool(re.search(r"费用|成本|金额", compact)),
    }


def _source_profile(brief: dict) -> dict:
    charts = set(brief.get("chart_type") or [])
    blob = " ".join(
        [
            str(brief.get("name") or ""),
            str(brief.get("desc") or ""),
            " ".join(str(item) for item in charts),
        ]
    )
    combined_changes = bool(re.search(r"新增、修改|修改和删除", blob))
    return {
        "count": bool(charts & {"single", "gauge"}) and bool(re.search(r"实例数|计数|总数|留空时是", blob)),
        "distribution": bool(charts & {"pie", "bar", "topN", "multiValue"}) and bool(re.search(r"分布|分类|分组|类型|占比", blob)),
        "cost": bool(re.search(r"费用|成本|金额", blob)),
        "growth": bool(re.search(r"新增|增长|净增", blob)) and not combined_changes,
        "all_changes": combined_changes,
        "relation": bool(re.search(r"关联|一跳", blob)),
        "trend": bool(charts & {"line", "bar"}),
    }


def _fit_adjustment(demand: dict, source: dict) -> int:
    score = 0
    if demand["count"] and source["count"]:
        score += 36
    if demand["count"] and source["cost"] and not demand["cost"]:
        score -= 48
    if demand["count"] and source["distribution"] and not demand["grouped"] and not demand["distribution"]:
        score -= 12
    if demand["count"] and source["relation"] and not demand["relation"]:
        score -= 24
    if demand["grouped"] and source["distribution"] and not source["cost"]:
        score += 16
    if demand["distribution"] and source["distribution"] and not source["cost"]:
        score += 24
    if demand["distribution"] and source["cost"] and not demand["cost"]:
        score -= 48
    if demand["growth"] and source["growth"]:
        score += 28
    if demand["growth"] and not source["growth"]:
        score -= 36
    if demand["growth"] and source["all_changes"]:
        score -= 40
    if demand["trend"] and source["trend"] and not demand["growth"]:
        score += 8
    return score


def _named_group(text: str) -> str:
    """「各业务数量」里的业务是统计维度。资源、实例这种泛称不是。"""
    match = re.search(r"(?:各|每个|按)([\u4e00-\u9fff]{2,6}?)(?:的)?(?:资源|实例|数量|总数|计数)", str(text or ""))
    if not match:
        return ""
    word = match.group(1)
    if word in {"资源", "实例", "数据", "当前"}:
        return ""
    return word


def _covers_named_group(brief: dict, word: str) -> bool:
    name, _tags, field_names, body = _brief_search_text(brief)
    return word in name or word in field_names or word in body


def requirement_gap(utterance: str, briefs: list[dict]) -> str:
    """口径会改变结果、又没有对应来源时，只指出这一项。"""
    notes = []
    word = _named_group(utterance)
    if word and not any(isinstance(item, dict) and _covers_named_group(item, word) for item in briefs or []):
        notes.append(f"按{word}统计这一项没有对应数据源，不能改用其它分类口径。")
    demand = _demand_profile(utterance)
    if demand["growth"] and not any(isinstance(item, dict) and _source_profile(item)["growth"] for item in briefs or []):
        notes.append("增长或新增这一项没有只统计新增或净增的数据源。同时包含新增、修改和删除的变更趋势不能当成新增或净增。")
    if not notes:
        return ""
    return "".join(notes) + "这些项说明缺口，其它项继续配置。"


def _explore_count_source(ranked, briefs, demand, requested_domains, limit):
    """计数需求的前几名里没有计数源时，用能力再找一条，不重复同一组条件。"""
    if not demand["count"] or any(_source_profile(item)["count"] for _, item in ranked[:limit]):
        return ranked
    seen_ids = {item.get("id") for _, item in ranked}
    best = None
    for brief in briefs:
        if brief.get("id") in seen_ids or not _source_profile(brief)["count"]:
            continue
        brief_domains = {_canonical_tag(item) for item in (brief.get("tags") or []) if _canonical_tag(item)}
        if requested_domains and not (requested_domains & brief_domains):
            continue
        score = 36 + 24 * len(requested_domains & brief_domains)
        if best is None or score > best[0]:
            best = (score, brief)
    if best is not None:
        ranked.append(best)
    return ranked


def search_briefs(
    requirements: list[dict],
    briefs: list[dict],
    *,
    limit_per_requirement: int = 5,
    total_limit: int = 20,
    utterance: str = "",
) -> list[dict]:
    """按语义领域和数据契约检索 brief。指定图表时每项最多 5 个，概览会补齐不同图表。"""
    briefs = [brief for brief in briefs if isinstance(brief, dict) and brief.get("recommendable") is not False]
    chosen: list[dict] = []
    seen: set[int] = set()
    for requirement in requirements:
        purpose = requirement.get("purpose") or "visualization"
        catalog = purpose == "catalog"
        query = _requirement_query(requirement)
        demand = _demand_profile(query)
        needles = {item for item in _tokens(query) if item not in _GENERIC_QUERY_TOKENS}
        requested_domains = _requested_domains(requirement, briefs) if purpose in {"visualization", "catalog"} else set()
        if catalog or purpose != "visualization":
            subject_tokens = set()
        else:
            subject_tokens = _requested_subject_tokens(requirement, requested_domains)
        chart_types = None if catalog else _accepted_chart_types(requirement.get("chartType"))
        overview = _is_overview(requirement)
        ranked = []
        for brief in briefs:
            if purpose == "visualization" and not brief.get("chart_type"):
                continue
            if purpose == "parameter_options" and not brief.get("option_ready"):
                continue
            if chart_types and not chart_types.intersection(brief.get("chart_type") or []):
                continue
            brief_domains = {_canonical_tag(item) for item in (brief.get("tags") or []) if _canonical_tag(item)}
            domain_matches = requested_domains & brief_domains
            if requested_domains and not domain_matches:
                continue
            name, tags, field_names, body = _brief_search_text(brief)
            if subject_tokens and not any(token in name or token in tags or token in field_names or token in body for token in subject_tokens):
                continue
            evidence_score = 24 * len(domain_matches)
            for needle in needles:
                if not needle:
                    continue
                if needle in name:
                    evidence_score += 4
                elif needle in tags or needle in field_names:
                    evidence_score += 2
                elif needle in body:
                    evidence_score += 1
            adjustment = _fit_adjustment(demand, _source_profile(brief))
            if evidence_score + adjustment <= 0:
                continue
            score = evidence_score + adjustment
            if chart_types:
                score += 3
            if overview:
                if any(_contains_term(name, term) for term in _OVERVIEW_TERMS):
                    score += 12
                number_fields = sum(
                    1
                    for field in (brief.get("fields") or [])
                    if isinstance(field, dict) and str(field.get("type") or "").casefold() in {"number", "integer", "float", "int", "double"}
                )
                score += min(number_fields, 6)
            ranked.append((score, brief))
        ranked = _explore_count_source(ranked, briefs, demand, requested_domains, limit_per_requirement)
        if catalog and not ranked and not requested_domains:
            ranked = [(1, brief) for brief in briefs if isinstance(brief, dict)]
        ranked.sort(key=lambda item: (-item[0], item[1].get("id") or 0))
        pins = [] if catalog or purpose != "visualization" else _interface_pins(briefs, utterance, chart_types)
        if overview and not chart_types and not catalog:
            picked = _prefer_chart_families(ranked, min(8, max(limit_per_requirement, 8)))
        else:
            cap = total_limit if catalog else limit_per_requirement
            picked = [brief for _, brief in ranked[:cap]]
            named = _named_group(query)
            if named:
                picked = [brief for brief in picked if _covers_named_group(brief, named)]
        if pins:
            pinned_ids = {item.get("id") for item in pins}
            picked = pins + [item for item in picked if item.get("id") not in pinned_ids]
        for brief in picked:
            source_id = brief.get("id")
            if source_id in seen:
                continue
            seen.add(source_id)
            chosen.append(brief)
            if len(chosen) >= total_limit:
                return chosen
    return chosen


def _clean_text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _add_field_name(names: set[str], value) -> None:
    if isinstance(value, str) and value.strip():
        names.add(value.strip())
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item.strip():
                names.add(item.strip())
            elif isinstance(item, dict) and item.get("field"):
                names.add(str(item["field"]).strip())


def _widget_fields(config: dict) -> set[str]:
    names: set[str] = set()
    for key in (
        "selectedFields",
        "descriptionField",
        "dimensionField",
        "valueField",
        "valueFields",
        "seriesField",
        "topNLabelField",
        "topNValueField",
        "multiValueLabelField",
        "multiValueValueField",
        "nodeGraphSourceField",
        "nodeGraphTargetField",
        "nodeGraphValueField",
        "nodeGraphTargetPortField",
        "pieScalarFields",
        "overlayFields",
        "overlaySeriesField",
    ):
        _add_field_name(names, config.get(key))
    calc = config.get("scalarCalc")
    if isinstance(calc, dict):
        _add_field_name(names, calc.get("field"))
        _add_field_name(names, calc.get("timeField"))
    for column in (config.get("tableConfig") or {}).get("columns") or []:
        if isinstance(column, dict) and column.get("key") and column.get("removed") is not True:
            names.add(str(column["key"]))
    timeline = config.get("eventTimeline")
    if isinstance(timeline, dict):
        for key in ("timeField", "titleField", "descriptionField", "categoryField", "statusField", "linkField"):
            _add_field_name(names, timeline.get(key))
    radar = config.get("radar")
    if isinstance(radar, dict):
        _add_field_name(names, radar.get("arrayNameField"))
        _add_field_name(names, radar.get("arrayValueField"))
    card = config.get("cardList")
    if isinstance(card, dict):
        for key in ("titleField", "descriptionField", "badgeField", "trailingPrimaryField", "trailingSecondaryField"):
            _add_field_name(names, card.get(key))
        leading = card.get("leading")
        if isinstance(leading, dict):
            _add_field_name(names, leading.get("field"))
    return names


def _proposal_grid_columns() -> int:
    return grid_columns()


_OVERLAY_KEYS = (
    "overlayFields",
    "overlaySeriesField",
    "overlayRightAxis",
    "overlayUnit",
    "overlayUnitId",
    "overlayConversionFactor",
    "overlayDecimalPlaces",
)
# 页面只从 valueConfig 读这些键。写在组件根上时收进来，和叠加字段同一条规则。
_VALUE_CONFIG_KEYS = (
    "singleStyle",
    "interaction",
    "scalarCalc",
    "filterBindings",
    "descriptionField",
    "gaugeMin",
    "gaugeMax",
    "gaugeShape",
    "decimalPlaces",
    "unit",
    "unitId",
    "conversionFactor",
    "displayLimit",
    "sortByValue",
    "stackBars",
    "referenceLines",
    "tableConfig",
    "eventTimeline",
    "cardList",
    "radar",
    "pieScalarFields",
    "seriesField",
    "valueMappings",
    "thresholdColors",
    "topNLabelField",
    "topNValueField",
    "topNScalarFields",
    "multiValueLabelField",
    "multiValueValueField",
    "nodeGraphIdentityMode",
    "nodeGraphSourceField",
    "nodeGraphTargetField",
    "nodeGraphValueField",
    "nodeGraphTargetPortField",
    "barMode",
    "barMax",
    "compare",
    "compareMode",
    "chartThemeMode",
    "autoScroll",
    "scrollSeconds",
)
_SINGLE_STYLE_FIELDS = ("showIcon", "iconSource", "iconKey", "iconImage", "iconPosition", "iconSize", "align")
_DEFAULT_ICON_KEY = "cc-default"
_ICON_CATALOG: list[dict] | None = None
_OPTION_CHOICE_LIMIT = 30

# 页面时间下拉里的固定预设。value 是分钟。自定义的选项值是 0，真正存盘是起止时间，不能当成可写入的范围。
# 来源：web/src/constants/shared.ts useTimeRangeList，且页面展示标签会丢掉 value 0。
TIME_RANGE_ASK_CHOICES = [
    {"label": "最近15分钟", "value": 15},
    {"label": "最近30分钟", "value": 30},
    {"label": "最近1小时", "value": 60},
    {"label": "最近6小时", "value": 360},
    {"label": "最近12小时", "value": 720},
    {"label": "最近1天", "value": 1440},
    {"label": "最近7天", "value": 10080},
    {"label": "最近30天", "value": 43200},
]

# 页面日期范围预设。存盘是 {rangeType}。custom 还要 startDate 和 endDate，不列进可直接写入的选项。
# 来源：web/src/app/ops-analysis/types/dateRange.ts 与 locales/zh.json dateRange。
DATE_RANGE_ASK_CHOICES = [
    {"label": "今天", "value": {"rangeType": "today"}},
    {"label": "昨天", "value": {"rangeType": "yesterday"}},
    {"label": "本周", "value": {"rangeType": "this_week"}},
    {"label": "上周", "value": {"rangeType": "last_week"}},
    {"label": "本月", "value": {"rangeType": "this_month"}},
    {"label": "上月", "value": {"rangeType": "last_month"}},
    {"label": "最近7天", "value": {"rangeType": "last_7_days"}},
    {"label": "最近30天", "value": {"rangeType": "last_30_days"}},
    {"label": "最近90天", "value": {"rangeType": "last_90_days"}},
]
_LOCAL_OPTION_MODULES = {
    "monitor": "apps.monitor.nats.monitor",
    "cmdb": "apps.cmdb.nats.nats",
    "alert": "apps.alerts.nats.nats",
    "alerts": "apps.alerts.nats.nats",
}


def _string_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    names = []
    for item in raw:
        text = item.strip() if isinstance(item, str) else ""
        if text and text not in names:
            names.append(text)
    return names


def _overlay_value_fields(config: dict) -> list[str]:
    dimension = _clean_text(config.get("dimensionField"))
    return [field for field in _string_list(config.get("overlayFields")) if field != dimension]


def _has_overlay_key(config: dict) -> bool:
    return any(key in config for key in _OVERLAY_KEYS)


def _overlay_issue(config: dict, chart_type: str) -> str | None:
    """跟编辑器保存同一条叠加规则。空的 overlayFields 是明确清空，不是缺字段。"""
    if not _has_overlay_key(config):
        return None
    if chart_type not in {"line", "bar"}:
        return "overlay"
    # 没写 overlayFields 是局部修改，画布上的叠加列由页面保留。
    if "overlayFields" not in config:
        return None
    fields = _overlay_value_fields(config)
    if not fields:
        return None
    if _line_bar_issue(config, require_complete=True):
        return "mapping"
    raw_series = _clean_text(config.get("overlaySeriesField"))
    dimension = _clean_text(config.get("dimensionField"))
    series = "" if raw_series and (raw_series == dimension or raw_series in fields) else raw_series
    if len(fields) >= 2 and series:
        return "overlay_series_conflict"
    return None


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _normalize_overlay(config: dict, chart_type: str) -> None:
    """没有叠加数值时不留下这 7 个键。右轴没打开时不写右轴单位。"""
    if chart_type not in {"line", "bar"} or not _has_overlay_key(config):
        return
    axis_written = "overlayRightAxis" in config
    right_axis = config.get("overlayRightAxis") is True
    if "overlayFields" not in config:
        if axis_written and not right_axis:
            config["overlayRightAxis"] = False
            for key in ("overlayUnit", "overlayUnitId", "overlayConversionFactor", "overlayDecimalPlaces"):
                config.pop(key, None)
        return
    fields = _overlay_value_fields(config)
    explicit = True
    raw_series_value = config.get("overlaySeriesField")
    series_explicitly_blank = isinstance(raw_series_value, str) and not raw_series_value.strip()
    raw_series = _clean_text(raw_series_value)
    unit = _clean_text(config.get("overlayUnit"))
    unit_id = _clean_text(config.get("overlayUnitId"))
    conversion = _finite_number(config.get("overlayConversionFactor"))
    places = _finite_number(config.get("overlayDecimalPlaces"))
    for key in _OVERLAY_KEYS:
        config.pop(key, None)
    if not fields:
        if explicit:
            config["overlayFields"] = []
        return
    config["overlayFields"] = fields
    dimension = _clean_text(config.get("dimensionField"))
    series = "" if not raw_series or raw_series == dimension or raw_series in fields else raw_series
    if series:
        config["overlaySeriesField"] = series
    elif series_explicitly_blank:
        # 只有空字符串才是明确清掉系列。丢掉这个键会被页面当成省略，旧系列会留下来。
        # 撞上类目或叠加列的值、以及非字符串，都不当成清空。
        config["overlaySeriesField"] = ""
    if not right_axis:
        if axis_written:
            config["overlayRightAxis"] = False
        return
    config["overlayRightAxis"] = True
    if unit:
        config["overlayUnit"] = unit
    if unit_id:
        config["overlayUnitId"] = unit_id
    if conversion is not None:
        config["overlayConversionFactor"] = conversion
    if places is not None:
        config["overlayDecimalPlaces"] = places


def _line_bar_issue(config: dict, *, require_complete: bool) -> str | None:
    """跟编辑器的折线/柱状映射同一条规则：空映射可以留下，写了一半或系列冲突则拒绝。"""
    dimension = _clean_text(config.get("dimensionField"))
    listed = isinstance(config.get("valueFields"), list)
    values = [item.strip() for item in config.get("valueFields") or [] if isinstance(item, str) and item.strip()] if listed else []
    legacy = _clean_text(config.get("valueField"))
    if not values and not listed and legacy:
        values = [legacy]
    raw_series = _clean_text(config.get("seriesField"))
    series = "" if raw_series and (raw_series == dimension or raw_series in values) else raw_series
    if not (dimension or values or raw_series):
        return "mapping" if require_complete else None
    if len(values) >= 2 and series:
        return "series_conflict"
    if not dimension or not values:
        return "mapping"
    return None


def _numbers_out_of_order(minimum, maximum) -> bool:
    if isinstance(minimum, bool) or isinstance(maximum, bool):
        return False
    if not isinstance(minimum, (int, float)) or not isinstance(maximum, (int, float)):
        return False
    return maximum <= minimum


def _bind_scalar_calc_field(config: dict) -> None:
    """求和、平均这些计算必须带字段。没写时用已选的数值字段，避免对整行做计算。"""
    calc = config.get("scalarCalc")
    if not isinstance(calc, dict) or _clean_text(calc.get("field")) or calc.get("method") in (None, "", "count"):
        return
    selected = config.get("selectedFields")
    if not isinstance(selected, list):
        return
    field = next((item.strip() for item in selected if isinstance(item, str) and item.strip()), None)
    if field:
        config["scalarCalc"] = {**calc, "field": field}


def _scalar_gaps(config: dict, chart_type: str) -> list[str]:
    raw = config.get("selectedFields")
    selected = [item.strip() for item in raw if isinstance(item, str) and item.strip()] if isinstance(raw, list) else []
    if isinstance(raw, str) and raw.strip():
        selected = [raw.strip()]
    calc = config.get("scalarCalc") if isinstance(config.get("scalarCalc"), dict) else {}
    method = _clean_text(calc.get("method")) if calc else ""
    gaps = []
    if method and method not in _SCALAR_METHODS:
        gaps.append("scalarCalc.method")
    elif method == "latest" and not _clean_text(calc.get("timeField")):
        gaps.append("scalarCalc.timeField")
    elif method in {"avg", "max", "min", "sum", "latest"} and not _clean_text(calc.get("field")):
        gaps.append("scalarCalc.field")
    elif not method and not selected:
        gaps.append("selectedFields")
    if chart_type != "gauge":
        return gaps
    if config.get("gaugeShape") not in (None, "", "semicircle", "circle"):
        gaps.append("gaugeShape")
    if _numbers_out_of_order(config.get("gaugeMin"), config.get("gaugeMax")):
        gaps.append("gaugeMax")
    return gaps


def _pie_gaps(config: dict) -> list[str]:
    gaps = []
    if bool(_clean_text(config.get("dimensionField"))) != bool(_clean_text(config.get("valueField"))):
        gaps.append("pie")
    scalar = config.get("pieScalarFields")
    if isinstance(scalar, list):
        filled = [item for item in scalar if isinstance(item, dict) and _clean_text(item.get("field"))]
        if len(filled) == 1:
            gaps.append("pieScalarFields")
    return gaps


def _table_gaps(config: dict) -> list[str]:
    table = config.get("tableConfig") if isinstance(config.get("tableConfig"), dict) else {}
    visible = [
        column
        for column in table.get("columns") or []
        if isinstance(column, dict) and _clean_text(column.get("key")) and column.get("visible") is not False and column.get("removed") is not True
    ]
    return ["tableConfig.columns"] if not visible else []


def _timeline_gaps(config: dict) -> list[str]:
    timeline = config.get("eventTimeline") if isinstance(config.get("eventTimeline"), dict) else {}
    gaps = []
    if not _clean_text(timeline.get("timeField")):
        gaps.append("eventTimeline.timeField")
    if not _clean_text(timeline.get("titleField")):
        gaps.append("eventTimeline.titleField")
    if timeline.get("sortOrder") not in (None, "", "asc", "desc"):
        gaps.append("eventTimeline.sortOrder")
    return gaps


def _radar_gaps(config: dict) -> list[str]:
    if not isinstance(config.get("radar"), dict):
        return []
    radar = config["radar"]
    indicators = [item for item in radar.get("indicators") or [] if isinstance(item, dict) and _clean_text(item.get("key"))]
    array_name = _clean_text(radar.get("arrayNameField"))
    array_value = _clean_text(radar.get("arrayValueField"))
    gaps = []
    if "indicators" in radar and not indicators and not (array_name and array_value):
        gaps.append("radar")
    elif bool(array_name) != bool(array_value) and not indicators:
        gaps.append("radar")
    if _numbers_out_of_order(radar.get("min"), radar.get("max")):
        gaps.append("radar.max")
    return gaps


def _card_list_gaps(config: dict) -> list[str]:
    if not isinstance(config.get("cardList"), dict):
        return []
    card = config["cardList"]
    gaps = []
    if "titleField" in card and not _clean_text(card.get("titleField")):
        gaps.append("cardList.titleField")
    leading = card.get("leading") if isinstance(card.get("leading"), dict) else {}
    if leading.get("type") == "field" and not _clean_text(leading.get("field")):
        gaps.append("cardList.leading.field")
    return gaps


def _node_graph_gaps(config: dict) -> list[str]:
    mode = _clean_text(config.get("nodeGraphIdentityMode")) or "ip"
    gaps = []
    if mode not in {"ip", "service"}:
        gaps.append("nodeGraphIdentityMode")
    for key in ("nodeGraphSourceField", "nodeGraphTargetField", "nodeGraphValueField"):
        if not _clean_text(config.get(key)):
            gaps.append(key)
    if mode == "service" and not _clean_text(config.get("nodeGraphTargetPortField")):
        gaps.append("nodeGraphTargetPortField")
    return gaps


def _editor_gaps(config: dict, chart_type: str) -> list[str]:
    """编辑器保存会拒绝的字段。推不出角色的 topN、空的折线/饼图仍按现有补全结果放行。"""
    if chart_type in {"single", "gauge"}:
        return _scalar_gaps(config, chart_type)
    if chart_type not in {"line", "bar"} and _has_overlay_key(config):
        return ["overlay"]
    if chart_type in {"line", "bar"}:
        issue = _line_bar_issue(config, require_complete=False)
        if issue:
            return [issue]
        overlay = _overlay_issue(config, chart_type)
        return [overlay] if overlay else []
    checks = {
        "pie": _pie_gaps,
        "table": _table_gaps,
        "eventTable": _table_gaps,
        "multiValue": lambda item: (
            ["multiValue"] if not _clean_text(item.get("multiValueLabelField")) or not _clean_text(item.get("multiValueValueField")) else []
        ),
        "eventTimeline": _timeline_gaps,
        "radar": _radar_gaps,
        "cardList": _card_list_gaps,
        "nodeGraph": _node_graph_gaps,
    }
    checker = checks.get(chart_type)
    return checker(config) if checker else []


def _gap_was_submitted(submitted: dict, gap: str) -> bool:
    """局部修改只核对这次写到的必填项。没写到的原配置留给页面合并保留。"""
    if gap in submitted:
        return True
    if "." in gap:
        return gap.split(".", 1)[0] in submitted
    aliases = {
        "pie": ("dimensionField", "valueField", "pieScalarFields"),
        "multiValue": ("multiValueLabelField", "multiValueValueField"),
        "overlay": _OVERLAY_KEYS,
        "mapping": ("dimensionField", "valueField", "valueFields", "seriesField"),
        "series_conflict": ("dimensionField", "valueField", "valueFields", "seriesField"),
        "overlay_series_conflict": _OVERLAY_KEYS,
    }
    return any(key in submitted for key in aliases.get(gap, ()))


def _param_labels(declared: dict) -> set[str]:
    return {label for label in (declared.get("alias_name"), declared.get("name")) if isinstance(label, str) and label}


def _clear_label_used_as_value(current: dict, declared: dict) -> None:
    """参数中文名不是可查询的值。动态选项没加载时，模型常把「主机」写进 instance_ids。"""
    value = current.get("value")
    labels = _param_labels(declared)
    if not labels or value in (None, ""):
        return
    default = declared.get("default")
    if isinstance(value, list):
        kept = [item for item in value if item not in labels or item == default]
        if len(kept) != len(value):
            current["value"] = kept
        return
    if isinstance(value, str) and value in labels and default != value:
        current["value"] = None


def _normalize_table_columns(config: dict, chart_type: str) -> None:
    table = config.get("tableConfig")
    if not isinstance(table, dict):
        return
    columns = table.get("columns")
    if not isinstance(columns, list):
        return
    normalized = []
    for index, column in enumerate(columns):
        if not isinstance(column, dict) or not column.get("key"):
            continue
        item = {
            **column,
            "title": column.get("title") or column["key"],
            "visible": True if column.get("visible") is None else column.get("visible"),
            "order": index if column.get("order") is None else column.get("order"),
        }
        if chart_type == "eventTable":
            item.pop("cellType", None)
            item.pop("valueMappings", None)
            item.pop("cellThresholdColors", None)
        normalized.append(item)
    config["tableConfig"] = {**table, "columns": normalized}


def _brief_by_id(by_id: dict, source_id):
    if source_id in by_id:
        return by_id[source_id]
    text = str(source_id)
    for key, brief in by_id.items():
        if str(key) == text:
            return brief
    return None


def _brief_for_datasource(by_id: dict, source_id):
    """数字 id 优先。对不上时，可见数据源里名称唯一相同才收成该 id。"""
    found = _brief_by_id(by_id, source_id)
    if found is not None:
        return found
    text = str(source_id or "").strip()
    if not text:
        return None
    matches = [brief for brief in by_id.values() if isinstance(brief, dict) and str(brief.get("name") or "").strip() == text]
    if len(matches) == 1:
        return matches[0]
    return None


def _dynamic_source_error(input_config, by_id: dict) -> str | None:
    if not isinstance(input_config, dict):
        return None
    source = input_config.get("optionsSource") or {}
    if not isinstance(source, dict) or source.get("type") != "dynamic":
        return None
    source_ref = source.get("sourceRef")
    if isinstance(source_ref, dict) and source_ref.get("type") and source_ref.get("value"):
        return None
    brief = _brief_by_id(by_id, source.get("sourceId"))
    if brief is None or not brief.get("option_ready"):
        return "options_source"
    names = {field["name"] for field in brief.get("fields") or []}
    if source.get("valueField") not in names or source.get("labelField") not in names:
        return "options_field"
    return None


def _brief_field_names(brief: dict) -> list[str]:
    return [str(field["name"]) for field in (brief.get("fields") or []) if isinstance(field, dict) and field.get("name")]


def _compact_source_index(briefs: list[dict], *, budget: int = 900) -> list[dict]:
    """失败时给模型的目录。优先保住 id，超长时从尾部去掉字段。"""
    entries = []
    for brief in briefs or []:
        if not isinstance(brief, dict) or brief.get("id") is None or not brief.get("chart_type"):
            continue
        entries.append(
            {
                "id": brief.get("id"),
                "name": brief.get("name") or "",
                "chart_type": list(brief.get("chart_type") or []),
                "fields": _brief_field_names(brief),
            }
        )

    def encoded() -> str:
        return json.dumps(entries, ensure_ascii=False, separators=(",", ":"))

    for entry in reversed(entries):
        if len(encoded()) <= budget:
            return entries
        entry["fields"] = []
    while entries and len(encoded()) > budget:
        entries.pop()
    return entries


def _source_index_for_missing(briefs: list[dict], pending: list) -> list[dict]:
    """没对上的引用排在目录前面，截断时不会把刚用到的数据源裁掉。"""
    needles = set()
    for item in pending or []:
        if isinstance(item, dict) and item.get("reason") == "datasource_not_found":
            text = str(item.get("dataSource") or "").strip()
            if text:
                needles.add(text)
    if not needles:
        return _compact_source_index(briefs)
    pinned = []
    rest = []
    for brief in briefs or []:
        if not isinstance(brief, dict):
            continue
        if str(brief.get("id") or "") in needles or str(brief.get("name") or "").strip() in needles:
            pinned.append(brief)
        else:
            rest.append(brief)
    return _compact_source_index([*pinned, *rest])


def _first_present(source: dict, keys: tuple[str, ...]):
    for key in keys:
        value = source.get(key)
        if value not in (None, "", []):
            return value
    return None


_PARAM_RECORD_KEYS = {"name", "value", "alias_name", "alias", "type", "filterType", "required", "inputConfig", "desc"}


def _is_single_param_record(raw: dict) -> bool:
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        return False
    if set(raw) - _PARAM_RECORD_KEYS:
        return False
    return any(key in raw for key in ("value", "filterType", "type", "alias_name", "alias"))


def _is_stored_param_value(value) -> bool:
    """标量，或页面允许整份收下的对象（日期范围的 rangeType）。不再往下拆键。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    if isinstance(value, list):
        return all(item is None or isinstance(item, (str, int, float, bool, dict)) for item in value)
    return isinstance(value, dict)


def _param_entries(raw) -> list[dict]:
    """收成页面使用的 [{name, value}]。已经是数组的保持原样。"""
    if isinstance(raw, list):
        return [dict(item) for item in raw if isinstance(item, dict)]
    if not isinstance(raw, dict) or not raw:
        return []
    if _is_single_param_record(raw):
        return [dict(raw)]
    entries = []
    for key, value in raw.items():
        if isinstance(key, str) and key.strip() and _is_stored_param_value(value):
            entries.append({"name": key, "value": value})
    return entries


def _params_on(container) -> list[dict]:
    if not isinstance(container, dict):
        return []
    for key in ("dataSourceParams", "data_source_params"):
        raw = container.get(key)
        if raw not in (None, ""):
            return _param_entries(raw)
    return []


def _write_param_list(container: dict) -> None:
    if not isinstance(container, dict):
        return
    present = None
    found = False
    for key in ("dataSourceParams", "data_source_params"):
        if key in container and container.get(key) not in (None, ""):
            present = container.get(key)
            found = True
            break
    if not found:
        return
    container["dataSourceParams"] = _param_entries(present)
    container.pop("data_source_params", None)


def _coerce_widget_item(item: dict) -> dict:
    """模型常把图表配置写在组件根上，收进 valueConfig 后再校验。"""
    config = dict(item.get("valueConfig") or {}) if isinstance(item.get("valueConfig"), dict) else {}
    aliases = {
        "chartType": ("chartType", "chart_type"),
        "dataSource": ("dataSource", "dataSourceId", "data_source_id", "data_source"),
        "selectedFields": ("selectedFields", "selected_fields"),
        "dimensionField": ("dimensionField", "dimension_field"),
        "valueField": ("valueField", "value_field"),
        "dataSourceParams": ("dataSourceParams", "data_source_params"),
    }
    for key, names in aliases.items():
        if config.get(key) not in (None, "", []):
            continue
        found = _first_present(item, names)
        if found not in (None, "", []):
            config[key] = found
    if not config.get("chartType"):
        kind = config.get("type") if _is_ai_chart_type(config.get("type")) else item.get("type")
        if isinstance(kind, str) and kind not in {"row", "group", "container"}:
            config["chartType"] = kind
    if "valueFields" not in config and isinstance(item.get("valueFields"), list):
        config["valueFields"] = item["valueFields"]
    if "sources" not in config and isinstance(item.get("sources"), list):
        config["sources"] = item["sources"]
    for key in _OVERLAY_KEYS:
        if key not in config and key in item:
            config[key] = item[key]
    for key in _VALUE_CONFIG_KEYS:
        if key not in config and key in item and item.get(key) not in (None, ""):
            config[key] = item[key]
    _assemble_single_style(config, item)
    if isinstance(config.get("singleStyle"), dict):
        config["singleStyle"] = _normalize_single_style(config["singleStyle"])
    if isinstance(config.get("interaction"), dict):
        normalized_link = _normalize_interaction_link(config["interaction"])
        if normalized_link is None:
            config.pop("interaction", None)
        else:
            config["interaction"] = normalized_link
    _write_param_list(config)
    sources = config.get("sources")
    if isinstance(sources, list):
        normalized_sources = []
        for source in sources:
            if not isinstance(source, dict):
                normalized_sources.append(source)
                continue
            copied = dict(source)
            _write_param_list(copied)
            normalized_sources.append(copied)
        config["sources"] = normalized_sources
    group_id = config.get("groupId") if "groupId" in config else item.get("groupId")
    coerced = {**item, "valueConfig": config}
    if isinstance(config.get("singleStyle"), dict):
        for key in _SINGLE_STYLE_FIELDS:
            coerced.pop(key, None)
    if "interaction" in config:
        coerced.pop("interaction", None)
    if group_id not in (None, "") and coerced.get("groupId") in (None, ""):
        coerced["groupId"] = group_id
    normalize_widget_field_shapes(config)
    return coerced


_FIELD_NAME_KEYS = ("name", "field", "key")
_FIELD_LIST_KEYS = ("selectedFields", "valueFields", "fields", "overlayFields")
_FIELD_OBJECT_LIST_KEYS = ("pieScalarFields", "topNScalarFields")
_FIELD_SCALAR_KEYS = (
    "dimensionField",
    "valueField",
    "seriesField",
    "descriptionField",
    "topNLabelField",
    "topNValueField",
    "multiValueLabelField",
    "multiValueValueField",
)


def unique_field_name(item) -> str:
    """对象里只有一个可确认的字段名时才取出。多个候选互相矛盾则不取。"""
    if isinstance(item, str):
        return item.strip()
    if not isinstance(item, dict):
        return ""
    found = []
    for key in _FIELD_NAME_KEYS:
        value = item.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in found:
            found.append(value.strip())
    return found[0] if len(found) == 1 else ""


def field_name_list(raw) -> list[str] | None:
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    if not isinstance(raw, list):
        return None
    names = []
    for item in raw:
        text = unique_field_name(item)
        if not text:
            return None
        if text not in names:
            names.append(text)
    return names


def _role_keys_for_chart(chart: str) -> set[str]:
    spec = widget_specs().get(str(chart or "")) or {}
    keys = set()
    for role in spec.get("roles") or []:
        if isinstance(role, dict) and role.get("key"):
            keys.add(str(role["key"]))
            keys.add(str(role["key"]).split(".", 1)[0])
    return keys


def normalize_widget_field_shapes(config: dict) -> None:
    """把能唯一确定的对象字段收成现有校验接受的名字。歧义形状保持原样。"""
    if not isinstance(config, dict):
        return
    chart = str(config.get("chartType") or "")
    for key in _FIELD_LIST_KEYS:
        if key not in config:
            continue
        names = field_name_list(config.get(key))
        if names is not None:
            config[key] = names
    for key in _FIELD_OBJECT_LIST_KEYS:
        raw = config.get(key)
        if not isinstance(raw, list):
            continue
        rewritten = []
        mapped = True
        for item in raw:
            if isinstance(item, str) and item.strip():
                rewritten.append(item)
                continue
            if isinstance(item, dict) and isinstance(item.get("field"), str) and item.get("field").strip():
                rewritten.append(item)
                continue
            name = unique_field_name(item)
            if not name or not isinstance(item, dict):
                mapped = False
                break
            copied = dict(item)
            copied["field"] = name
            rewritten.append(copied)
        if mapped:
            config[key] = rewritten
    for key in _FIELD_SCALAR_KEYS:
        value = config.get(key)
        if isinstance(value, dict):
            name = unique_field_name(value)
            if name:
                config[key] = name
    raw_fields = config.get("fields")
    if isinstance(raw_fields, dict):
        allowed = _role_keys_for_chart(chart)
        if allowed and raw_fields and all(str(key) in allowed for key in raw_fields):
            mapped = True
            for key, value in raw_fields.items():
                name = unique_field_name(value) if not isinstance(value, str) else value.strip()
                if not name:
                    mapped = False
                    break
                if "." in str(key):
                    parent, child = str(key).split(".", 1)
                    nested = dict(config.get(parent) or {}) if isinstance(config.get(parent), dict) else {}
                    if nested.get(child) not in (None, "", name):
                        mapped = False
                        break
                    nested[child] = name
                    config[parent] = nested
                elif config.get(key) in (None, "", []):
                    config[key] = [name] if key in _FIELD_LIST_KEYS else name
                elif config.get(key) != name and config.get(key) != [name]:
                    mapped = False
                    break
            if mapped:
                config.pop("fields", None)


def _widget_field_keys(config: dict) -> list[str]:
    keys = []
    selected = config.get("selectedFields")
    if isinstance(selected, list):
        keys.extend(str(item) for item in selected if item)
    for key in ("dimensionField", "valueField"):
        if config.get(key):
            keys.append(str(config[key]))
    return keys


_REQUIRED_ROLE_PAIRS = {
    "dimensionField",
    "valueField",
    "topNLabelField",
    "topNValueField",
    "multiValueLabelField",
    "multiValueValueField",
}


def _role_value(config: dict, key: str):
    if "." in key:
        parent, child = key.split(".", 1)
        nested = config.get(parent)
        if isinstance(nested, dict):
            return nested.get(child)
        return None
    return config.get(key)


_LABEL_TERMS = ("名称", "分组", "对象", "name", "label", "title", "display", "model", "key", "category")
_VALUE_TERMS = ("费用", "合计", "数量", "实例", "占比", "健康", "count", "cost", "total", "amount", "score", "value", "pct", "rate", "percent")
_LABEL_ROLE_KEYS = {"dimensionField", "topNLabelField", "multiValueLabelField"}


def _field_semantics(field: dict) -> str:
    return " ".join(str(field.get(key) or "") for key in ("name", "title", "desc")).casefold()


def _semantic_role_field(fields: list[dict], *, label: bool, used: set[str], selected_names: set[str], source_text: str) -> dict | None:
    """按名称和说明推荐字段。展示和数值都会被页面转换，不看声明类型。"""
    terms = _LABEL_TERMS if label else _VALUE_TERMS
    avoid = _VALUE_TERMS if label else _LABEL_TERMS
    best = None
    best_score = None
    for index, field in enumerate(fields):
        name = str(field.get("name") or "")
        if not name or name in used:
            continue
        text = _field_semantics(field)
        matched = sum(1 for term in terms if term.casefold() in text)
        if matched <= 0:
            continue
        score = matched * 3
        score -= sum(3 for term in avoid if term.casefold() in text)
        if any(term.casefold() in source_text and term.casefold() in text for term in terms):
            score += 2
        if name in selected_names:
            score += 1
        if label and (name.casefold().endswith("_id") or text.endswith("id")):
            score -= 2
        if score <= 0:
            continue
        rank = (score, name in selected_names, -index)
        if best_score is None or rank > best_score:
            best = field
            best_score = rank
    return best


def _fill_missing_role_fields(config: dict, chart_type: str, source: dict) -> None:
    """必填的展示字段和数值字段为空时，按字段语义补上。不查询数据源。"""
    fields = [field for field in (source.get("fields") or []) if isinstance(field, dict) and field.get("name")]
    if not fields:
        return
    spec = widget_specs().get(str(chart_type or "")) or {}
    from apps.operation_analysis.services.dashboard_widget_draft import _set_role

    selected_names = {str(item) for item in (config.get("selectedFields") or []) if item}
    source_text = " ".join(str(source.get(key) or "") for key in ("name", "desc")).casefold()
    used: set[str] = set()
    for role in spec.get("roles") or []:
        if isinstance(role, dict):
            current = _role_value(config, str(role.get("key") or ""))
            if current not in (None, "", []):
                used.add(str(current))
    for role in spec.get("roles") or []:
        if not isinstance(role, dict) or not role.get("required"):
            continue
        key = str(role.get("key") or "")
        if key not in _REQUIRED_ROLE_PAIRS:
            continue
        if _role_value(config, key) not in (None, "", []):
            continue
        picked = _semantic_role_field(
            fields,
            label=key in _LABEL_ROLE_KEYS,
            used=used,
            selected_names=selected_names,
            source_text=source_text,
        )
        if picked is None or not picked.get("name"):
            continue
        _set_role(config, key, picked["name"])
        used.add(picked["name"])


def _label_widget(item: dict, config: dict, source: dict) -> dict:
    """单值卡用字段中文名做标题、字段说明做描述。趋势和表格保留数据源名称。"""
    fields = {str(field.get("name")): field for field in (source.get("fields") or []) if isinstance(field, dict) and field.get("name")}
    keys = _widget_field_keys(config)
    primary = fields.get(keys[0]) if keys else None
    title = str((primary or {}).get("title") or "").strip()
    description = str((primary or {}).get("desc") or "").strip()
    chart_type = str(config.get("chartType") or "")
    source_name = str(source.get("name") or "").strip()
    if chart_type not in {"single", "gauge"}:
        title = source_name or title
        description = str(source.get("desc") or "").strip() or description
    elif description == title:
        description = str(source.get("desc") or "").strip()
    name = str(item.get("name") or "").strip() or str(item.get("title") or "").strip()
    raw_names = set(keys)
    raw_names.add(chart_type)
    if title and (not name or name in raw_names):
        name = title
    labeled = {**item, "name": name or source_name}
    current = str(item.get("description") or "").strip()
    if description and description != labeled["name"] and (not current or current in raw_names):
        labeled["description"] = description
    return labeled


_PERCENT_TERMS = ("占比", "%", "percent", "pct")
_COUNT_TERMS = ("数量", "实例", "count")


def _refresh_ms(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return _REFRESH_MS.get(int(value))


def _valid_thresholds(value) -> bool:
    if not isinstance(value, list) or not value:
        return False
    return all(isinstance(item, dict) and item.get("color") and item.get("value") not in (None, "") for item in value)


def _valid_mappings(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def _apply_display_format(config: dict, source: dict) -> None:
    """保留模型写上的单位、精度、阈值和值映射。没写时只按字段说明补占比或数量。"""
    factor = config.get("conversionFactor")
    if "conversionFactor" in config and (isinstance(factor, bool) or not isinstance(factor, (int, float))):
        config.pop("conversionFactor", None)
    places = config.get("decimalPlaces")
    if "decimalPlaces" in config and (isinstance(places, bool) or type(places) is not int or not 0 <= places <= 8):
        config.pop("decimalPlaces", None)
    if "thresholdColors" in config and not _valid_thresholds(config.get("thresholdColors")):
        config.pop("thresholdColors", None)
    if "valueMappings" in config and not _valid_mappings(config.get("valueMappings")):
        config.pop("valueMappings", None)
    if config.get("unitId") or "decimalPlaces" in config:
        return
    value_name = config.get("valueField") or config.get("topNValueField") or config.get("multiValueValueField")
    selected = config.get("selectedFields")
    if not value_name and isinstance(selected, list) and selected:
        value_name = selected[0]
    field = next((item for item in (source.get("fields") or []) if isinstance(item, dict) and item.get("name") == value_name), None)
    text = _field_semantics(field or {}).casefold()
    if any(term.casefold() in text for term in _PERCENT_TERMS):
        config["unitId"] = "percent"
        config["decimalPlaces"] = 2
    elif any(term.casefold() in text for term in _COUNT_TERMS):
        config["decimalPlaces"] = 0


def _assemble_single_style(config: dict, item: dict) -> None:
    """图标字段有时散落在组件根上。页面只读 valueConfig.singleStyle。"""
    current = config.get("singleStyle")
    style = dict(current) if isinstance(current, dict) else {}
    for source in (item, config):
        if not isinstance(source, dict):
            continue
        for key in _SINGLE_STYLE_FIELDS:
            if style.get(key) not in (None, "") or key not in source or source.get(key) in (None, ""):
                continue
            style[key] = source[key]
    if style:
        config["singleStyle"] = style


def _normalize_single_style(style: dict) -> dict:
    """图标尺寸和位置只保留编辑器认的值。不认的尺寸丢掉，避免写成 48 这种像素。"""
    cleaned = dict(style)
    if "iconSize" in cleaned and cleaned.get("iconSize") not in _ICON_SIZES:
        cleaned.pop("iconSize", None)
    if "iconPosition" in cleaned and cleaned.get("iconPosition") not in {"left", "right"}:
        cleaned.pop("iconPosition", None)
    return cleaned


def _icon_catalog() -> list[dict]:
    global _ICON_CATALOG
    if _ICON_CATALOG is not None:
        return _ICON_CATALOG
    root = Path(__file__).resolve().parents[4] / "web" / "public" / "assets"
    entries = []
    seen = set()
    for folder in ("icons-realistic", "icons"):
        directory = root / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.svg")):
            stem = path.stem
            key, _, name = stem.partition("_")
            if not key:
                continue
            token = (key, name, stem, folder)
            if token in seen:
                continue
            seen.add(token)
            entries.append({"key": key, "name": name, "stem": stem, "source": folder})
    _ICON_CATALOG = entries
    return entries


def _icon_hits(token: str, catalog: list[dict]) -> list[dict]:
    folded = token.strip().casefold()
    if not folded:
        return []

    def unique(items: list[dict]) -> list[dict]:
        chosen = []
        seen_keys = set()
        for item in items:
            if item["key"] in seen_keys:
                continue
            seen_keys.add(item["key"])
            chosen.append(item)
        return chosen

    by_key = unique([item for item in catalog if item["key"].casefold() == folded])
    if by_key:
        return by_key
    by_name = unique([item for item in catalog if item["name"] and item["name"].casefold() == folded])
    if by_name:
        return by_name
    return unique([item for item in catalog if item["stem"].casefold() == folded or f"{item['source']}/{item['stem']}".casefold() == folded])


def _icon_failure(index: int, icon_key: str, hits: list[dict]) -> dict:
    item = {"index": index, "iconKey": icon_key}
    if hits:
        shown = []
        for hit in hits:
            if len(shown) >= _OPTION_CHOICE_LIMIT:
                item["choicesTruncated"] = True
                break
            shown.append({"label": hit["name"] or hit["key"], "value": hit["key"]})
        item["choices"] = shown
    return {"ok": False, "reason": "icon_key", "pending": [item]}


def _canonicalize_single_style(style, index: int):
    """iconKey 必须是图标库里的 id。没写时用默认图标，编出来的名字不写入。"""
    if not isinstance(style, dict):
        return style, None
    cleaned = dict(style)
    if cleaned.get("iconSource") == "upload":
        return cleaned, None
    icon_key = cleaned.get("iconKey")
    text = icon_key.strip() if isinstance(icon_key, str) else ""
    if not text:
        if cleaned.get("showIcon") is True:
            cleaned["iconKey"] = _DEFAULT_ICON_KEY
            cleaned["iconSource"] = "builtin"
        return cleaned, None
    catalog = _icon_catalog()
    if not catalog:
        return cleaned, None
    hits = _icon_hits(text, catalog)
    if len(hits) == 1:
        cleaned["iconKey"] = hits[0]["key"]
        cleaned["iconSource"] = "builtin"
        return cleaned, None
    return cleaned, _icon_failure(index, text, hits)


def _normalize_interaction_link(link: dict) -> dict | None:
    """页面只认 kind、url、openMode。打开新标签这类别名收成这三项。"""
    if link.get("enable") is False:
        return None
    url = link.get("url")
    if not isinstance(url, str) or not url.strip():
        return link
    kind = link.get("kind")
    if kind not in {"title", "data"}:
        kind = "data" if link.get("type") == "data" else "title"
    open_mode = link.get("openMode")
    if open_mode not in {"sameTab", "newTab"}:
        open_mode = "newTab" if link.get("openInNewTab") is True else "sameTab"
    name = link.get("name") if isinstance(link.get("name"), str) else ""
    return {"kind": kind, "name": name, "url": url.strip(), "openMode": open_mode}


def _declared_option_source(declared: dict) -> dict:
    config = declared.get("inputConfig") if isinstance(declared.get("inputConfig"), dict) else {}
    source = config.get("optionsSource") if isinstance(config.get("optionsSource"), dict) else {}
    return source


def _upstream_refs(source: dict) -> dict[str, str]:
    raw = source.get("queryParams") if isinstance(source, dict) else None
    if not isinstance(raw, dict):
        return {}
    refs = {}
    for key, spec in raw.items():
        if isinstance(key, str) and isinstance(spec, dict) and isinstance(spec.get("ref"), str) and spec["ref"].strip():
            refs[key] = spec["ref"].strip()
    return refs


def _empty_param_value(value) -> bool:
    return value in (None, "", [])


def _match_option_value(token, choices: list[dict]):
    if isinstance(token, list) or token in (None, ""):
        return None
    if isinstance(token, dict):
        for item in choices:
            if item.get("value") == token:
                return item.get("value")
        return None
    text = str(token).strip()
    if not text:
        return None
    for item in choices:
        if item.get("value") == token or str(item.get("value")) == text:
            return item.get("value")
    folded = text.casefold()
    for item in choices:
        if str(item.get("label") or "").strip().casefold() == folded:
            return item.get("value")
    return None


def _rewrite_param_value(param: dict, choices: list[dict], multiple: bool) -> str:
    value = param.get("value")
    if _empty_param_value(value):
        return "ok"
    tokens = value if isinstance(value, list) else [value]
    resolved = []
    for token in tokens:
        matched = _match_option_value(token, choices)
        if matched is None:
            return "miss"
        resolved.append(matched)
    param["value"] = resolved if isinstance(value, list) or multiple else resolved[0]
    return "ok"


def _option_failure(index: int, param: dict, *, choices: list[dict] | None = None, missing_upstream: str | None = None) -> dict:
    item = {
        "index": index,
        "name": param.get("name"),
        "alias": param.get("alias_name") or param.get("name"),
    }
    if missing_upstream:
        item["missingUpstream"] = missing_upstream
    else:
        shown = []
        for choice in choices or []:
            if len(shown) >= _OPTION_CHOICE_LIMIT:
                item["choicesTruncated"] = True
                break
            shown.append({"label": choice.get("label"), "value": choice.get("value")})
        item["choices"] = shown
    return {"ok": False, "reason": "param_option", "pending": [item]}


def _param_multiple(declared: dict) -> bool:
    config = declared.get("inputConfig") if isinstance(declared.get("inputConfig"), dict) else {}
    return bool(config.get("multiple"))


def _load_option_choices(source: dict, query: dict, option_rows):
    if option_rows is None:
        return None
    try:
        rows = option_rows(source.get("sourceId"), source.get("sourceRef"), query)
    except Exception as exc:
        logger.warning(
            "event=dashboard_option_rows_failed source_ref=%s error_type=%s",
            source.get("sourceRef"),
            type(exc).__name__,
        )
        return None
    if not isinstance(rows, list):
        return None
    return _choices_from_rows(rows, source.get("valueField"), source.get("labelField"))


def _choose_required_options(choices: list, utterance: str, multiple: bool) -> tuple[list, bool]:
    """用用户原话对选项的名称和值。唯一对上才返回；单选对上多个则不选。"""
    usable = [item for item in choices or [] if isinstance(item, dict) and item.get("value") not in (None, "")]
    if not usable:
        return [], False
    text = compact_text(user_utterance(utterance))
    found = []
    seen = set()
    if text:
        for item in usable:
            needles = []
            label = compact_text(str(item.get("label") or ""))
            value = compact_text(str(item.get("value") or ""))
            if len(label) >= 2 and label in text:
                needles.append(label)
            if len(value) >= 2 and value != label and value in text:
                needles.append(value)
            if not needles:
                continue
            key = str(item.get("value"))
            if key in seen:
                continue
            seen.add(key)
            found.append((item, needles))
    hits = []
    for item, needles in found:
        covered = False
        for other, other_needles in found:
            if other is item:
                continue
            if all(any(needle != longer and needle in longer for longer in other_needles) for needle in needles):
                covered = True
                break
        if not covered:
            hits.append(item)
    if len(hits) == 1 or (multiple and len(hits) > 1):
        return hits, True
    return [], False


def _resolve_declared_default(default, choices: list[dict], multiple: bool):
    """声明默认能落到这些选项时返回选项值。没有选项时原样返回。对不上返回 None。"""
    if _empty_param_value(default):
        return None
    if not choices:
        if multiple and not isinstance(default, list):
            return [default]
        return default
    if not multiple and isinstance(default, list):
        return None
    tokens = default if isinstance(default, list) else [default]
    resolved = []
    for token in tokens:
        matched = _match_option_value(token, choices)
        if matched is None:
            return None
        resolved.append(matched)
    return resolved if multiple else resolved[0]


def _choices_for_value(value, choices: list[dict]) -> list[dict]:
    tokens = value if isinstance(value, list) else [value]
    chosen = []
    for token in tokens:
        found = next((item for item in choices if item.get("value") == token), None)
        chosen.append(found or {"label": "" if token in (None, "") else str(token), "value": token})
    return chosen


def _fill_from_choices_or_default(param, declared, choices, utterance, fills, widget_id) -> bool:
    """唯一对上才写入。对不上时，声明默认落在选项里才写入，并记 fromUtterance 为 false。"""
    multiple = _param_multiple(declared)
    if choices:
        chosen, matched = _choose_required_options(choices, utterance, multiple)
        if chosen:
            value = [item["value"] for item in chosen] if multiple else chosen[0]["value"]
            param["value"] = value
            _note_param_fill(fills, declared, chosen, matched, value, widget_id)
            return True
    resolved = _resolve_declared_default(declared.get("default"), choices or [], multiple)
    if resolved is None:
        return False
    param["value"] = resolved
    _note_param_fill(fills, declared, _choices_for_value(resolved, choices or []), False, resolved, widget_id)
    return True


_UTTERANCE_SPLIT_RE = re.compile(r"[。！？!?；;]+")
_CUSTOM_ONLY = {
    "自定义",
    "用自定义",
    "选择自定义",
    "选自定义",
    "自定义时间",
    "自定义日期",
    "自定义时间范围",
    "自定义日期范围",
    "时间自定义",
    "日期自定义",
}
_DATETIME_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MS_MIN = 10**12
_CUSTOM_CHOICE = {"label": "自定义", "requires": "start_end"}
_ALIAS_SPECIFIER = ("选择", "用", "为", "是", "选", "填", "：", ":")
_REJECT_FLUFF = {"请", "一下", "下", "帮我", "给我", "要", "的", "这个", "那个", "请择"}


def _utterance_parts(utterance: str) -> list[str]:
    """按用户句切开。工具把同一轮更早的用户句用换行接在前面，先后还在。"""
    text = user_utterance(utterance).strip()
    if not text:
        return []
    parts = []
    for line in text.splitlines():
        for piece in _UTTERANCE_SPLIT_RE.split(line):
            piece = piece.strip()
            if piece:
                parts.append(piece)
    return parts


def _labels_in_part(choices, part: str) -> list[dict]:
    text = compact_text(user_utterance(part))
    found = []
    seen = set()
    for item in choices or []:
        if not isinstance(item, dict):
            continue
        label = compact_text(str(item.get("label") or ""))
        if len(label) < 2 or label not in text:
            continue
        key = str(item.get("value"))
        if key in seen:
            continue
        seen.add(key)
        found.append(item)
    return found


def _parse_utc_ms(token: str):
    """没写时区的起止按 UTC 收成毫秒。页面把无时区的时间字符串也按 UTC 解析。"""
    normalized = token.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(normalized, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        return int(parsed.timestamp() * 1000)
    return None


def _strict_date(value: str) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _spoken_time_bounds(part: str):
    tokens = _DATETIME_RE.findall(part)
    if len(tokens) < 2:
        return None
    start = _parse_utc_ms(tokens[0])
    end = _parse_utc_ms(tokens[1])
    if start is None or end is None or start > end:
        return "invalid"
    return [start, end]


def _spoken_date_bounds(part: str):
    tokens = _DATE_RE.findall(part)
    if len(tokens) < 2:
        return None
    start, end = tokens[0], tokens[1]
    if not _strict_date(start) or not _strict_date(end) or start > end:
        return "invalid"
    return {"rangeType": "custom", "startDate": start, "endDate": end}


def _is_custom_time_value(value) -> bool:
    if not isinstance(value, list) or len(value) != 2:
        return False
    if any(isinstance(item, bool) or not isinstance(item, int) for item in value):
        return False
    start, end = value
    return start >= _MS_MIN and end >= _MS_MIN and start <= end


def _is_custom_date_value(value) -> bool:
    if not isinstance(value, dict) or value.get("rangeType") != "custom":
        return False
    if set(value) - {"rangeType", "startDate", "endDate"}:
        return False
    start = value.get("startDate")
    end = value.get("endDate")
    return _strict_date(start) and _strict_date(end) and start <= end


def _accepted_custom_value(declared: dict, value) -> bool:
    if declared.get("type") == "timeRange":
        return _is_custom_time_value(value)
    if declared.get("type") == "dateRange":
        return _is_custom_date_value(value)
    return False


def _is_bare_custom_request(part: str, alias: str) -> bool:
    compact = compact_text(part)
    if compact in _CUSTOM_ONLY:
        return True
    alias_compact = compact_text(alias)
    return bool(alias_compact and len(alias_compact) >= 2 and alias_compact in compact and "自定义" in part)


def _rejected_phrase(part: str, alias: str) -> str:
    """去掉参数名和开头的「用 / 为 / 是」，留下用户说的那个值。值中间的字不删。"""
    text = str(part or "")
    if alias:
        text = text.replace(alias, "", 1)
    text = text.strip(" ，,。:：")
    changed = True
    while changed and text:
        changed = False
        for token in (*_ALIAS_SPECIFIER, "从"):
            if token and text.startswith(token):
                text = text[len(token) :].strip(" ，,。:：")
                changed = True
                break
    return text or str(part or "").strip()


def _custom_from_part(declared: dict, part: str):
    kind = declared.get("type")
    if kind == "timeRange":
        parsed = _spoken_time_bounds(part)
    elif kind == "dateRange":
        parsed = _spoken_date_bounds(part)
    else:
        return None
    alias = str(declared.get("alias_name") or declared.get("name") or "")
    if parsed == "invalid":
        return ("reject", _rejected_phrase(part, alias), "invalid")
    if isinstance(parsed, (list, dict)):
        return ("value", parsed, "custom")
    if _is_bare_custom_request(part, alias):
        return ("reject", "自定义", "custom_missing")
    return None


def _mentions_param_value(part: str, alias: str) -> bool:
    """点了参数名并且跟着一个对不上选项的值，才算用户指定了不合理的值。"""
    compact = compact_text(part)
    alias_compact = compact_text(alias)
    if not alias_compact or len(alias_compact) < 2 or alias_compact not in compact:
        return False
    if not any(token in part for token in _ALIAS_SPECIFIER):
        return False
    phrase = compact_text(_rejected_phrase(part, alias))
    return len(phrase) >= 2 and phrase not in _REJECT_FLUFF


def _user_param_decision(declared: dict, choices: list, utterance: str):
    """较晚的唯一指定优先。同一句对上多个选项不是新的指定，继续看更早的句子。"""
    if not choices and declared.get("type") not in {"timeRange", "dateRange"}:
        return ("none", None, None)
    multiple = _param_multiple(declared)
    alias = str(declared.get("alias_name") or declared.get("name") or "")
    for part in reversed(_utterance_parts(utterance)):
        if choices:
            chosen, matched = _choose_required_options(choices, part, multiple)
            if matched and chosen:
                value = [item["value"] for item in chosen] if multiple else chosen[0]["value"]
                return ("value", value, chosen)
            if not multiple and len(_labels_in_part(choices, part)) > 1:
                continue
        custom = _custom_from_part(declared, part)
        if custom is not None:
            return custom
        if choices and _mentions_param_value(part, alias):
            return ("reject", _rejected_phrase(part, alias), "invalid")
    return ("none", None, None)


def _rejected_value_failure(index, param, declared, choices, rejected, *, custom_missing=False):
    shown, truncated = _shown_choices(choices or [])
    item = {
        "index": index,
        "name": declared.get("name") or param.get("name"),
        "alias": declared.get("alias_name") or param.get("alias_name") or declared.get("name"),
        "rejected": rejected,
    }
    if shown:
        item["choices"] = shown
    if truncated:
        item["choicesTruncated"] = True
    if declared.get("type") in {"timeRange", "dateRange"}:
        item["customChoice"] = dict(_CUSTOM_CHOICE)
    if custom_missing:
        item["needRange"] = True
    return {"ok": False, "reason": "param_value_rejected", "pending": [item]}


def _apply_user_decision(current, declared, choices, utterance, fills, widget_id, index):
    """用户指定了合法值就写入，包括覆盖方案里已有的合法值。不合理则不应用。"""
    kind, payload, extra = _user_param_decision(declared, choices, utterance)
    if kind == "value":
        current["value"] = payload
        chosen = [{"label": "自定义", "value": payload}] if extra == "custom" else extra
        _note_param_fill(fills, declared, chosen, True, payload, widget_id)
        return None
    if kind == "reject":
        return _rejected_value_failure(
            index,
            current,
            declared,
            choices,
            payload,
            custom_missing=extra == "custom_missing",
        )
    return None


def _note_param_fill(fills, declared: dict, chosen: list, matched: bool, value, widget_id) -> None:
    if fills is None:
        return
    fills.append(
        {
            "widget": widget_id,
            "name": declared.get("name"),
            "alias": declared.get("alias_name") or declared.get("name"),
            "label": ["" if item.get("label") in (None, "") else str(item.get("label")) for item in chosen],
            "value": value,
            "fromUtterance": matched,
        }
    )


def _fill_open_upstream(name, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen):
    """上游还空时，先查它自己不依赖未定参数的选项。用户点名且唯一才写入，查不到就不问下游。"""
    if not isinstance(name, str) or name in seen or option_rows is None:
        return None, None
    current = by_name.get(name)
    if not isinstance(current, dict):
        return None, None
    if not _empty_param_value(current.get("value")):
        return current.get("value"), None
    declared = declared_by_name.get(name) or {}
    source = _declared_option_source(declared)
    if source.get("type") != "dynamic":
        return None, None
    seen.add(name)
    query = {}
    for key, ref in _upstream_refs(source).items():
        value, failure = _fill_open_upstream(ref, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen)
        if failure or _empty_param_value(value):
            return None, failure
        query[key] = value
    choices = _load_option_choices(source, query, option_rows) or []
    if not choices:
        return None, None
    failure = _apply_user_decision(current, declared, choices, utterance, fills, widget_id, index)
    if failure:
        return None, failure
    if _empty_param_value(current.get("value")):
        _fill_from_choices_or_default(current, declared, choices, utterance, fills, widget_id)
    if _empty_param_value(current.get("value")):
        return None, None
    return current.get("value"), None


def _upstream_query_value(ref, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen):
    upstream = by_name.get(ref)
    value = upstream.get("value") if isinstance(upstream, dict) else None
    if not _empty_param_value(value):
        return value, None
    declared = declared_by_name.get(ref) or {}
    if declared.get("required") and declared.get("filterType") != "filter":
        return None, "blocked"
    return _fill_open_upstream(ref, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen)


def _fill_required_dynamic_params(
    params: list,
    declared_by_name: dict,
    index: int,
    option_rows,
    utterance: str = "",
    fills=None,
    widget_id=None,
) -> dict | None:
    """必填动态参数：用户指定了就写入，包括覆盖已写的合法值；指定的值不在选项里则不应用。没指定且值为空时，唯一对上才写入，否则声明默认落在选项里才写入。上游先补，再查下游。"""
    if option_rows is None:
        return None
    by_name = {item.get("name"): item for item in params if isinstance(item, dict)}
    pending = []
    for param in params:
        declared = declared_by_name.get(param.get("name")) or {}
        source = _declared_option_source(declared)
        if source.get("type") != "dynamic" or declared.get("filterType") == "filter" or not declared.get("required"):
            continue
        pending.append(param)
    while pending:
        names = {item.get("name") for item in pending}
        ready = []
        waiting = []
        for param in pending:
            declared = declared_by_name.get(param.get("name")) or {}
            refs = _upstream_refs(_declared_option_source(declared))
            if any(ref in names for ref in refs.values()):
                waiting.append(param)
            else:
                ready.append(param)
        if not ready:
            return None
        for param in ready:
            declared = declared_by_name.get(param.get("name")) or {}
            source = _declared_option_source(declared)
            query = {}
            blocked = False
            seen = set()
            for key, ref in _upstream_refs(source).items():
                upstream_value, failure = _upstream_query_value(ref, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen)
                if failure == "blocked":
                    blocked = True
                    break
                if failure:
                    return failure
                if _empty_param_value(upstream_value):
                    return _option_failure(index, param, missing_upstream=ref)
                query[key] = upstream_value
            if blocked:
                continue
            choices = _load_option_choices(source, query, option_rows) or []
            failure = _apply_user_decision(param, declared, choices, utterance, fills, widget_id, index)
            if failure:
                return failure
            if not _empty_param_value(param.get("value")):
                continue
            if not choices:
                return _option_failure(index, param, choices=[])
            _fill_from_choices_or_default(param, declared, choices, utterance, fills, widget_id)
        pending = waiting
    return None


def _choices_from_rows(rows, value_field, label_field) -> list[dict]:
    if not isinstance(rows, list) or not isinstance(value_field, str) or not value_field:
        return []
    choices = []
    for row in rows:
        if not isinstance(row, dict) or row.get(value_field) in (None, ""):
            continue
        label = row.get(label_field) if isinstance(label_field, str) else None
        choices.append({"label": "" if label in (None, "") else str(label), "value": row.get(value_field)})
    return choices


def _align_option_values(
    params: list, declared_by_name: dict, index: int, option_rows, utterance: str = "", fills=None, widget_id=None
) -> dict | None:
    """把写上的名称收成该参数选项里的值。对不上就不改画布，把选项交回。"""
    by_name = {item.get("name"): item for item in params if isinstance(item, dict)}
    dynamic = []
    for param in params:
        declared = declared_by_name.get(param.get("name")) or {}
        source = _declared_option_source(declared)
        if _empty_param_value(param.get("value")):
            continue
        multiple = bool((declared.get("inputConfig") or {}).get("multiple")) if isinstance(declared.get("inputConfig"), dict) else False
        if source.get("type") == "static":
            if _rewrite_param_value(param, static_param_choices(declared), multiple) == "miss":
                return _option_failure(index, param, choices=static_param_choices(declared))
        elif source.get("type") == "dynamic":
            dynamic.append(param)
        else:
            presets = _preset_ask_choices(declared)
            if not presets:
                continue
            if _accepted_custom_value(declared, param.get("value")):
                continue
            if _rewrite_param_value(param, presets, False) == "miss":
                return _option_failure(index, param, choices=presets)
    pending = dynamic
    while pending:
        names = {item.get("name") for item in pending}
        ready = []
        waiting = []
        for param in pending:
            declared = declared_by_name.get(param.get("name")) or {}
            refs = _upstream_refs(_declared_option_source(declared))
            if any(ref in names for ref in refs.values()):
                waiting.append(param)
            else:
                ready.append(param)
        if not ready:
            return None
        for param in ready:
            declared = declared_by_name.get(param.get("name")) or {}
            source = _declared_option_source(declared)
            query = {}
            seen = set()
            for key, ref in _upstream_refs(source).items():
                upstream_value, failure = _upstream_query_value(ref, by_name, declared_by_name, option_rows, utterance, fills, widget_id, index, seen)
                if failure not in (None, "blocked"):
                    return failure
                if failure == "blocked" or _empty_param_value(upstream_value):
                    return _option_failure(index, param, missing_upstream=ref)
                query[key] = upstream_value
            if option_rows is None:
                continue
            try:
                rows = option_rows(source.get("sourceId"), source.get("sourceRef"), query)
            except Exception as exc:
                logger.warning(
                    "event=dashboard_option_rows_failed param=%s error_type=%s",
                    param.get("name"),
                    type(exc).__name__,
                )
                continue
            if not isinstance(rows, list):
                continue
            choices = _choices_from_rows(rows, source.get("valueField"), source.get("labelField"))
            multiple = bool((declared.get("inputConfig") or {}).get("multiple")) if isinstance(declared.get("inputConfig"), dict) else False
            if _rewrite_param_value(param, choices, multiple) == "miss":
                return _option_failure(index, param, choices=choices)
        pending = waiting
    return None


def _completion_choices(declared: dict, organization_choices=None) -> list[dict]:
    """补值对原话用的选项，与询问时 pending.choices 相同。有静态选项时不用页面预设。"""
    if _param_control(declared) == "organization":
        return list(organization_choices or [])
    static = static_param_choices(declared)
    if static:
        return static
    presets = _preset_ask_choices(declared)
    return list(presets or [])


def _same_saved_source(stored_source, proposal_source) -> bool:
    if stored_source in (None, "") or proposal_source in (None, ""):
        return False
    return str(stored_source) == str(proposal_source)


def _saved_value_map(entry) -> dict:
    values = {}
    if not isinstance(entry, dict):
        return values
    for item in entry.get("params") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and "value" in item and item.get("value") not in (None,):
            values[item["name"]] = item.get("value")
    return values


def _stored_widget(stored_widgets, item):
    if not isinstance(stored_widgets, dict):
        return None
    stored = stored_widgets.get(item.get("i") or item.get("id"))
    return stored if isinstance(stored, dict) else None


def _saved_values_for_widget(stored_widgets, item, proposal_source):
    """同一张卡、同一个数据源，才用已存参数。方案没写数据源时不在这里补。"""
    stored = _stored_widget(stored_widgets, item)
    if stored is None or not _same_saved_source(stored.get("dataSource"), proposal_source):
        return None
    return _saved_value_map(stored)


def _saved_values_for_source(stored_widgets, item, slot, proposal_source):
    stored = _stored_widget(stored_widgets, item)
    sources = stored.get("sources") if isinstance(stored, dict) else None
    if not isinstance(sources, list) or slot >= len(sources) or not isinstance(sources[slot], dict):
        return None
    if not _same_saved_source(sources[slot].get("dataSource"), proposal_source):
        return None
    return _saved_value_map(sources[slot])


def _apply_saved_value(current, saved_values) -> bool:
    """用户没指定、方案也没写时，用这张卡已存的非空值。不记成用户指定或声明默认。"""
    if not isinstance(saved_values, dict) or not _empty_param_value(current.get("value")):
        return False
    value = saved_values.get(current.get("name"))
    if _empty_param_value(value):
        return False
    current["value"] = value
    return True


def _complete_declared_params(
    provided: dict,
    source: dict,
    index: int,
    by_id: dict,
    option_rows=None,
    utterance: str = "",
    fills=None,
    widget_id=None,
    organization_choices=None,
    saved_values=None,
) -> tuple[list, list, dict | None]:
    params = []
    pending = []
    declared_by_name = {}
    for declared in source.get("params") or []:
        if not isinstance(declared, dict) or not declared.get("name"):
            continue
        declared_by_name[declared["name"]] = declared
        submitted_item = provided.get(declared["name"])
        current = dict(submitted_item or {})
        current["name"] = declared["name"]
        cleared = isinstance(submitted_item, dict) and submitted_item.get("value") == ""
        current.setdefault("alias_name", declared.get("alias_name"))
        current.setdefault("type", declared.get("type"))
        current.setdefault("filterType", declared.get("filterType"))
        current.setdefault("required", declared.get("required"))
        if declared.get("inputConfig") and not isinstance(current.get("inputConfig"), dict):
            current["inputConfig"] = declared.get("inputConfig")
        _clear_label_used_as_value(current, declared)
        if declared.get("filterType") == "fixed":
            if declared.get("default") not in (None, ""):
                current["value"] = declared.get("default")
        elif declared.get("required") and declared.get("filterType") != "filter":
            source_type = _declared_option_source(declared).get("type")
            if _param_control(declared) == "organization" or source_type != "dynamic":
                choices = _completion_choices(declared, organization_choices)
                failure = _apply_user_decision(current, declared, choices, utterance, fills, widget_id, index)
                if failure:
                    return params, pending, failure
                if cleared:
                    current["value"] = submitted_item.get("value")
                elif _empty_param_value(current.get("value")) and not _apply_saved_value(current, saved_values):
                    _fill_from_choices_or_default(current, declared, choices, utterance, fills, widget_id)
            elif cleared:
                current["value"] = submitted_item.get("value")
            elif _empty_param_value(current.get("value")):
                _apply_saved_value(current, saved_values)
        elif declared.get("required") and declared.get("filterType") == "filter":
            if cleared:
                current["value"] = submitted_item.get("value")
            else:
                if _empty_param_value(current.get("value")) and declared.get("default") not in (None, ""):
                    current["value"] = declared.get("default")
                if _empty_param_value(current.get("value")):
                    choices = static_param_choices(declared)
                    if choices:
                        multiple = _param_multiple(declared)
                        current["value"] = [choices[0]["value"]] if multiple else choices[0]["value"]
        elif cleared:
            current["value"] = submitted_item.get("value")
        elif _empty_param_value(current.get("value")):
            if not _apply_saved_value(current, saved_values):
                current.pop("value", None)
        params.append(current)
    failure = _align_option_values(params, declared_by_name, index, option_rows, utterance, fills, widget_id)
    if failure:
        return params, pending, failure
    failure = _fill_required_dynamic_params(params, declared_by_name, index, option_rows, utterance, fills, widget_id)
    if failure:
        return params, pending, failure
    for current in params:
        declared = declared_by_name.get(current.get("name")) or {}
        if declared.get("required") and _empty_param_value(current.get("value")) and declared.get("filterType") != "filter":
            pending.append(_required_param_gap(declared, params, index, option_rows, organization_choices, widget_id))
    return params, pending, None


def _required_param_gap(declared, params, index, option_rows, organization_choices, widget_id) -> dict:
    item = {
        "index": index,
        "reason": "required_param",
        "name": declared["name"],
        "alias": declared.get("alias_name") or declared["name"],
    }
    choices, missing_upstream = _ask_choices(declared, params, option_rows, organization_choices)
    if missing_upstream:
        item["missingUpstream"] = missing_upstream
    elif choices:
        shown, truncated = _shown_choices(choices)
        if shown:
            item["choices"] = shown
        if truncated:
            item["choicesTruncated"] = True
    if declared.get("type") in {"timeRange", "dateRange"} and _preset_ask_choices(declared):
        item["customChoice"] = dict(_CUSTOM_CHOICE)
    if widget_id:
        item["i"] = widget_id
    return item


def _strip_invalid_options_source(config: dict, by_id: dict, skipped: list, ident, name) -> bool:
    """选项源 id 或字段不合法时只去掉这次的 optionsSource。其它 inputConfig 留下。"""
    if not isinstance(config, dict) or not _dynamic_source_error(config, by_id):
        return False
    config.pop("optionsSource", None)
    skipped.append({"i": ident, "name": name, "reason": "options-source-invalid"})
    return True


def _static_value_token(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _static_options_invalid(config) -> bool:
    if not isinstance(config, dict):
        return False
    source = config.get("optionsSource")
    if not isinstance(source, dict) or source.get("type") != "static":
        return False
    items = source.get("staticItems")
    if not isinstance(items, list) or not items:
        return True
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            return True
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            return True
        token = _static_value_token(item.get("value"))
        if token is None or token in seen:
            return True
        seen.add(token)
    return False


def _clean_written_input(config, by_id: dict, skipped: list, ident, name, *, filter_param: bool) -> None:
    """非法动态源、不完整自定义选项和不能开的组件内切换只剥这一处。"""
    if not isinstance(config, dict):
        return
    if _strip_invalid_options_source(config, by_id, skipped, ident, name):
        pass
    elif _static_options_invalid(config):
        config.pop("optionsSource", None)
        skipped.append({"i": ident, "name": name, "reason": "static-options-invalid"})
    if config.get("componentSwitch") is True:
        control = config.get("control")
        if filter_param:
            reason = "component-switch-unsupported"
        elif control not in {"select", "radio"}:
            reason = "component-switch-control"
        else:
            reason = None
        if reason:
            # 删键会被页面当成省略并写回画布上的旧开关。显式 false 才是关掉。
            config["componentSwitch"] = False
            skipped.append({"i": ident, "name": name, "reason": reason})


def _strip_param_options_sources(params, by_id: dict, skipped: list, owner_i) -> None:
    for param in params or []:
        if not isinstance(param, dict):
            continue
        config = param.get("inputConfig")
        filter_param = param.get("filterType") in {"filter", "fixed"}
        _clean_written_input(config, by_id, skipped, owner_i, param.get("name"), filter_param=filter_param)
        if isinstance(config, dict) and not config:
            param.pop("inputConfig", None)


def _normalize_editor_defaults(config: dict, chart_type: str) -> None:
    if chart_type == "eventTimeline":
        timeline = dict(config.get("eventTimeline") or {}) if isinstance(config.get("eventTimeline"), dict) else {}
        if timeline.get("sortOrder") in (None, ""):
            timeline["sortOrder"] = "desc"
        config["eventTimeline"] = timeline
    if chart_type == "nodeGraph" and not config.get("nodeGraphIdentityMode"):
        config["nodeGraphIdentityMode"] = "ip"


def _partner_origin(x, y, width, height) -> tuple:
    """第二路优先放在右侧。右侧放不下 24 列时改到同一宽度的下一行，避免坐标落到画布外。"""
    if x + width + width <= _proposal_grid_columns():
        return x + width, y
    return x, y + height


def _cell_number(value, *, exclusive: bool):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if exclusive:
        return value if value > 0 else None
    return value if value >= 0 else None


def _copy_source_mapping(source: dict) -> dict:
    copied = {
        "chartType": source.get("chartType"),
        "dataSource": source.get("dataSource"),
    }
    for key in (
        "dimensionField",
        "valueField",
        "valueFields",
        "seriesField",
        "unit",
        "unitId",
        "conversionFactor",
        "decimalPlaces",
        "displayLimit",
        "sortByValue",
        "stackBars",
        "referenceLines",
        "thresholdColors",
        "mergeTitle",
        "mergeDescription",
        "interaction",
        "filterBindings",
        "dataSourceParams",
        "x",
        "y",
        "w",
        "h",
        "groupId",
    ):
        if key in source:
            copied[key] = source[key]
    return copied


def _prepare_composed_widget(
    item: dict,
    config: dict,
    by_id: dict,
    index: int,
    option_rows=None,
    utterance: str = "",
    fills=None,
    organization_choices=None,
    stored_widgets=None,
) -> dict:
    stored = _stored_widget(stored_widgets, item)
    if _composed_partial_same_binding(stored, config):
        written = {key: value for key, value in config.items() if key != "sources"}
        written["chartType"] = "composedLineBar"
        sources = config.get("sources")
        if isinstance(sources, list) and any(isinstance(source, dict) and ("dataSourceParams" in source or "params" in source) for source in sources):
            written["sources"] = [
                {key: source[key] for key in ("dataSource", "dataSourceParams", "params") if isinstance(source, dict) and key in source}
                for source in sources
            ]
        return {"status": "ok", "item": {**item, "valueConfig": written}, "skipped": []}
    sources = config.get("sources")
    if not isinstance(sources, list) or len(sources) != 2:
        return {
            "status": "fail",
            "payload": {
                "ok": False,
                "reason": "incomplete_widget",
                "pending": [{"index": index, "chartType": "composedLineBar", "missing": ["sources"]}],
            },
        }
    prepared = []
    pending = []
    option_skips = []
    first_brief = None
    for slot, source in enumerate(sources):
        if not isinstance(source, dict):
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "incomplete_widget",
                    "pending": [{"index": index, "slot": slot, "chartType": "composedLineBar", "missing": ["sources"]}],
                },
            }
        chart = source.get("chartType")
        if any(key in source for key in _OVERLAY_KEYS):
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "incomplete_widget",
                    "pending": [{"index": index, "slot": slot, "chartType": "composedLineBar", "missing": ["overlay"]}],
                },
            }
        if chart not in {"line", "bar"}:
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "incomplete_widget",
                    "pending": [{"index": index, "slot": slot, "chartType": chart, "missing": ["chartType"]}],
                },
            }
        brief = _brief_for_datasource(by_id, source.get("dataSource"))
        if brief is None:
            pending.append({"index": index, "slot": slot, "reason": "datasource_not_found", "dataSource": source.get("dataSource")})
            continue
        if first_brief is None:
            first_brief = brief
        if chart not in (brief.get("chart_type") or []):
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "chart_type_mismatch",
                    "pending": [
                        {
                            "index": index,
                            "slot": slot,
                            "chartType": chart,
                            "allowedChartTypes": list(brief.get("chart_type") or []),
                            "fields": _brief_field_names(brief),
                        }
                    ],
                },
            }
        known = {field["name"] for field in brief.get("fields") or []}
        unknown = sorted(name for name in _source_field_names(source) if name not in known)
        if unknown:
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "unknown_field",
                    "pending": [{"index": index, "slot": slot, "fields": unknown, "allowedFields": sorted(known)}],
                },
            }
        issue = _line_bar_issue(source, require_complete=True)
        if issue:
            return {
                "status": "fail",
                "payload": {
                    "ok": False,
                    "reason": "incomplete_widget",
                    "pending": [{"index": index, "slot": slot, "chartType": chart, "missing": [issue]}],
                },
            }
        copied = _copy_source_mapping(source)
        copied["dataSource"] = brief.get("id")
        copied["chartType"] = chart
        provided = {param.get("name"): param for param in _params_on(source) if param.get("name")}
        params, param_pending, option_failure = _complete_declared_params(
            provided,
            brief,
            index,
            by_id,
            option_rows,
            utterance,
            fills,
            item.get("i") or item.get("id"),
            organization_choices,
            _saved_values_for_source(stored_widgets, item, slot, source.get("dataSource")),
        )
        if option_failure:
            return {"status": "fail", "payload": option_failure}
        pending.extend({**item, "slot": slot} for item in param_pending)
        if params:
            copied["dataSourceParams"] = params
        else:
            copied.pop("dataSourceParams", None)
        _strip_param_options_sources(copied.get("dataSourceParams"), by_id, option_skips, item.get("i") or item.get("id"))
        _apply_display_format(copied, brief)
        geometry = _source_geometry(copied, item, slot)
        if geometry is None:
            return {
                "status": "fail",
                "payload": {"ok": False, "reason": "incomplete_widget", "pending": [{"index": index, "slot": slot, "missing": ["geometry"]}]},
            }
        copied.update(geometry)
        if not isinstance(copied.get("mergeTitle"), str):
            copied["mergeTitle"] = str(item.get("name") or ("柱状" if chart == "bar" else "折线"))
        prepared.append(copied)
    if pending:
        return {"status": "pending", "pending": pending}
    source_ids = [source.get("dataSource") for source in prepared]
    if len(source_ids) == 2 and source_ids[0] == source_ids[1]:
        return {
            "status": "fail",
            "payload": {
                "ok": False,
                "reason": "same_source_composed",
                "pending": [{"index": index, "chartType": "composedLineBar", "dataSource": source_ids[0]}],
            },
        }
    widget_config = {"chartType": "composedLineBar", "sources": prepared}
    return {
        "status": "ok",
        "item": _label_widget({**item, "valueConfig": widget_config}, widget_config, first_brief or {}),
        "skipped": option_skips,
    }


def _source_field_names(source: dict) -> set[str]:
    names: set[str] = set()
    for key in ("dimensionField", "valueField", "seriesField"):
        _add_field_name(names, source.get(key))
    _add_field_name(names, source.get("valueFields"))
    return names


def _source_geometry(source: dict, widget: dict, slot: int) -> dict | None:
    keys = ("x", "y", "w", "h")
    present = [key for key in keys if key in source and source.get(key) is not None]
    parsed = {}
    for key in present:
        number = _cell_number(source.get(key), exclusive=key in {"w", "h"})
        if number is None:
            return None
        parsed[key] = number
    if len(parsed) == 4:
        group_id = source.get("groupId") if "groupId" in source else widget.get("groupId") if slot == 0 else None
    else:
        if present:
            return None
        base_x = _cell_number(widget.get("x"), exclusive=False)
        base_y = _cell_number(widget.get("y"), exclusive=False)
        base_w = _cell_number(widget.get("w"), exclusive=True)
        base_h = _cell_number(widget.get("h"), exclusive=True)
        parsed = {
            "x": 0 if base_x is None else base_x,
            "y": 0 if base_y is None else base_y,
            "w": 8 if base_w is None else base_w,
            "h": 6 if base_h is None else base_h,
            "_geometryDefault": True,
        }
        if slot == 1 and "_geometryDefault" in parsed:
            parsed["x"], parsed["y"] = _partner_origin(parsed["x"], parsed["y"], parsed["w"], parsed["h"])
        group_id = widget.get("groupId") if "groupId" in widget else None
    if group_id in (None, ""):
        group_id = None
    elif not isinstance(group_id, str):
        return None
    parsed["groupId"] = group_id
    return parsed


def _apply_default_source_geometry(layout: list[dict]) -> None:
    for item in layout:
        config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else None
        if not config or config.get("chartType") != "composedLineBar" or "sources" not in config:
            continue
        sources = []
        for slot, source in enumerate(config.get("sources") or []):
            if not isinstance(source, dict) or not source.get("_geometryDefault"):
                sources.append(source)
                continue
            x = int(item.get("x") or 0)
            y = int(item.get("y") or 0)
            width = int(item.get("w") or 8)
            height = int(item.get("h") or 6)
            if slot == 1:
                x, y = _partner_origin(x, y, width, height)
            sources.append({**source, "x": x, "y": y, "w": width, "h": height, "groupId": source.get("groupId"), "_geometryDefault": None})
            sources[-1].pop("_geometryDefault", None)
        config["sources"] = sources


def _public_group(item: dict) -> dict:
    return {key: item.get(key) for key in ("i", "id", "name", "description", "x", "y", "w", "h", "removed") if key in item}


def _check_data_variables(proposal: dict, by_id: dict) -> dict | None:
    other = proposal.get("otherConfig")
    if not isinstance(other, dict) or "dataVariables" not in other:
        return None
    variables = other.get("dataVariables")
    if not isinstance(variables, list):
        return {"ok": False, "reason": "data_variable", "pending": [{"reason": "not_list"}]}
    pending = []
    for index, item in enumerate(variables):
        if not isinstance(item, dict) or not _clean_text(item.get("id")) or not _clean_text(item.get("valueField")):
            pending.append({"index": index, "reason": "invalid"})
            continue
        brief = _brief_by_id(by_id, item.get("dataSourceId"))
        if brief is None:
            pending.append({"index": index, "reason": "datasource_not_found", "dataSource": item.get("dataSourceId")})
            continue
        known = {field["name"] for field in brief.get("fields") or []}
        if _clean_text(item.get("valueField")) not in known:
            pending.append({"index": index, "reason": "unknown_field", "field": _clean_text(item.get("valueField")), "allowedFields": sorted(known)})
        if "params" in item and not isinstance(item.get("params"), dict):
            pending.append({"index": index, "reason": "params"})
        bindings = item.get("filterBindings")
        if bindings is not None and (not isinstance(bindings, dict) or any(not isinstance(flag, bool) for flag in bindings.values())):
            pending.append({"index": index, "reason": "filterBindings"})
        if "paramInputs" in item and not isinstance(item.get("paramInputs"), dict):
            pending.append({"index": index, "reason": "paramInputs"})
    if pending:
        return {"ok": False, "reason": "data_variable", "pending": pending}
    return None


def _separate_colliding_group_ids(layout: list, groups: list) -> tuple[list, list]:
    """分组编号和组件编号相同的时候，组件进不了组。给分组换编号，再把组件指过去。"""
    widget_ids = {item.get("i") for item in layout if isinstance(item, dict) and isinstance(item.get("i"), str)}
    used = set(widget_ids)
    for group in groups:
        if isinstance(group, dict):
            gid = group.get("i") or group.get("id")
            if isinstance(gid, str):
                used.add(gid)
    mapping = {}
    rewritten = []
    for index, group in enumerate(groups):
        if not isinstance(group, dict):
            rewritten.append(group)
            continue
        gid = group.get("i") or group.get("id")
        if isinstance(gid, str) and gid in widget_ids:
            new_id = f"group-{index + 1}"
            while new_id in used:
                new_id = f"{new_id}-x"
            used.add(new_id)
            mapping[gid] = new_id
            group = {key: value for key, value in group.items() if key != "id"}
            group["i"] = new_id
        rewritten.append(group)
    if not mapping:
        return layout, rewritten
    next_layout = []
    for item in layout:
        if not isinstance(item, dict):
            next_layout.append(item)
            continue
        updated = item
        current = item.get("groupId")
        if current in mapping:
            updated = {**updated, "groupId": mapping[current]}
        elif current in (None, "") and item.get("i") in mapping:
            updated = {**updated, "groupId": mapping[item.get("i")]}
        next_layout.append(updated)
    return next_layout, rewritten


def _finish_proposal(proposal: dict, layout: list, lifted_groups: list) -> dict:
    finished = {**proposal, "layout": layout}
    finished.pop("otherConfig", None)
    finished.pop("refreshInterval", None)
    if "filters" not in proposal:
        finished.pop("filters", None)
    elif isinstance(proposal.get("filters"), list):
        finished["filters"] = proposal.get("filters")
    if "groups" in proposal or lifted_groups:
        raw = proposal.get("groups") if isinstance(proposal.get("groups"), list) else []
        layout, groups = _separate_colliding_group_ids(layout, [*raw, *[_public_group(item) for item in lifted_groups]])
        finished["layout"] = layout
        finished["groups"] = groups
    finished.update(_page_settings(proposal))
    return finished


def _page_settings(proposal: dict) -> dict:
    settings = {}
    other = proposal.get("otherConfig")
    if isinstance(other, dict) and other:
        settings["otherConfig"] = other
    refresh = _refresh_ms(proposal.get("refreshInterval"))
    if refresh is not None:
        settings["refreshInterval"] = refresh
    return settings


OPTION_LIST_LIMIT = 40


def option_list_briefs(briefs: list[dict], *, limit: int = OPTION_LIST_LIMIT) -> list[dict]:
    """不出图、至少两个字段的列表。交给模型按语义决定要不要当作参数下拉，服务端不挑选。"""
    rows = [brief for brief in briefs if isinstance(brief, dict) and not brief.get("chart_type") and brief.get("option_ready")]
    rows.sort(key=lambda brief: brief.get("id") or 0)
    return rows[:limit]


def _chart_type_mismatch(index: int, chart_type, source: dict) -> dict:
    return {
        "ok": False,
        "reason": "chart_type_mismatch",
        "pending": [
            {
                "index": index,
                "chartType": chart_type,
                "allowedChartTypes": list(source.get("chart_type") or []),
                "fields": _brief_field_names(source),
            }
        ],
    }


def _drop_retired_topn(config: dict) -> None:
    """编辑器保存 TopN 时丢掉这三项。准备阶段同样丢掉，不因此失败或记入 skipped。"""
    for key in ("topNScalarFields", "barMode", "barMax"):
        config.pop(key, None)


def _note_dashboard_scroll(config: dict, item: dict, skipped: list) -> None:
    """仪表盘没有自动滚动。写了就去掉，并留下模型能看见的原因。组件其余配置仍写入。"""
    found = "autoScroll" in config or "scrollSeconds" in config
    config.pop("autoScroll", None)
    config.pop("scrollSeconds", None)
    for source in config.get("sources") or []:
        if not isinstance(source, dict):
            continue
        if "autoScroll" in source or "scrollSeconds" in source:
            found = True
        source.pop("autoScroll", None)
        source.pop("scrollSeconds", None)
    if not found:
        return
    skipped.append(
        {
            "i": item.get("i") or item.get("id"),
            "name": item.get("name"),
            "reason": "dashboard-no-auto-scroll",
        }
    )


def _submitted_config(config: dict) -> dict:
    submitted = {key: value for key, value in config.items() if key != "dataSourceParams"}
    params = config.get("dataSourceParams")
    if isinstance(params, list):
        submitted["dataSourceParams"] = [dict(item) if isinstance(item, dict) else item for item in params]
    return submitted


def _inherit_omitted_source(config: dict, item: dict, stored_widgets) -> bool:
    """只在对上当前组件、且提案没写数据源时，用这张卡原来的数据源做校验。显式提交的值不回退。"""
    stored = _stored_widget(stored_widgets, item)
    inherited = False
    if "dataSource" not in config or config.get("dataSource") is None:
        source = stored.get("dataSource") if isinstance(stored, dict) else None
        if source not in (None, ""):
            config["dataSource"] = source
            inherited = True
    if isinstance(stored, dict) and _same_saved_source(stored.get("dataSource"), config.get("dataSource")):
        stored_config = stored.get("valueConfig") if isinstance(stored.get("valueConfig"), dict) else stored
        for key in ("dimensionField", "valueField", "selectedFields"):
            if config.get(key) in (None, "", []) and stored_config.get(key) not in (None, "", []):
                config[key] = stored_config.get(key)
    return inherited


def _partial_same_binding(stored, source_id, chart_type) -> bool:
    """图表类型和数据源都没变时，省略数据源和显式提交原编号是同一种局部修改。"""
    if not isinstance(stored, dict) or not _same_saved_source(stored.get("dataSource"), source_id):
        return False
    stored_chart = stored.get("chartType")
    return isinstance(stored_chart, str) and bool(stored_chart) and stored_chart == str(chart_type or "")


_COMPOSED_SOURCE_REPEAT_KEYS = frozenset({"dataSource", "dataSourceParams", "params"})


def _composed_partial_same_binding(stored, config) -> bool:
    """已有合成图没换槽位数据源时，省略 sources 或只重复原编号都是局部修改。"""
    if not isinstance(stored, dict) or stored.get("chartType") != "composedLineBar":
        return False
    if "sources" not in config:
        return True
    stored_sources = stored.get("sources")
    sources = config.get("sources")
    if not isinstance(stored_sources, list) or not isinstance(sources, list):
        return False
    if len(stored_sources) != 2 or len(sources) != 2:
        return False
    for stored_source, source in zip(stored_sources, sources):
        if not isinstance(stored_source, dict) or not isinstance(source, dict):
            return False
        if not _same_saved_source(stored_source.get("dataSource"), source.get("dataSource")):
            return False
        if set(source) - _COMPOSED_SOURCE_REPEAT_KEYS:
            return False
    return True


def _validated_param_delta(submitted: dict, validated: dict, fills, widget_id) -> list:
    """参数名来自提交或用户原话。值只取校验后仍存在的声明参数，不把未声明参数写回去。"""
    by_name = {}
    validated_params = []
    for param in validated.get("dataSourceParams") or []:
        if not isinstance(param, dict) or not isinstance(param.get("name"), str) or not param.get("name"):
            continue
        by_name[param["name"]] = param
        validated_params.append(param)
    spoken = set()
    for fill in fills or []:
        if not isinstance(fill, dict) or fill.get("fromUtterance") is not True:
            continue
        if fill.get("widget") not in (None, widget_id):
            continue
        if isinstance(fill.get("name"), str) and fill.get("name"):
            spoken.add(fill["name"])
    ordered = []
    seen = set()
    for param in submitted.get("dataSourceParams") or []:
        name = param.get("name") if isinstance(param, dict) else None
        if name in by_name and name not in seen:
            ordered.append(name)
            seen.add(name)
    for param in validated_params:
        name = param["name"]
        if name in spoken and name not in seen:
            ordered.append(name)
            seen.add(name)
    kept = []
    for name in ordered:
        current = by_name[name]
        if "value" not in current:
            continue
        kept.append({"name": name, "value": current.get("value")})
    return kept


def _partial_delta(submitted: dict, validated: dict, fills, item: dict) -> dict:
    """提交内容只决定改哪些字段。写回值必须是校验和清理之后还留着的结果。"""
    delta = {}
    for key in submitted:
        if key in {"dataSource", "dataSourceParams"} or key not in validated:
            continue
        delta[key] = validated[key]
    params = _validated_param_delta(submitted, validated, fills, item.get("i") or item.get("id"))
    if params:
        delta["dataSourceParams"] = params
    return delta


def _take_datasource_widget(
    item: dict,
    config: dict,
    chart_type,
    index: int,
    by_id: dict,
    pending: list,
    layout: list,
    skipped: list,
    option_rows=None,
    utterance: str = "",
    fills=None,
    organization_choices=None,
    stored_widgets=None,
) -> dict | None:
    _drop_retired_topn(config)
    normalize_widget_field_shapes(config)
    submitted = _submitted_config(config)
    _inherit_omitted_source(config, item, stored_widgets)
    source = _brief_for_datasource(by_id, config.get("dataSource"))
    if source is None:
        pending.append({"index": index, "reason": "datasource_not_found", "dataSource": config.get("dataSource")})
        return None
    config["dataSource"] = source.get("id")
    if chart_type not in (source.get("chart_type") or []):
        return _chart_type_mismatch(index, chart_type, source)
    known_fields = {field["name"] for field in source.get("fields") or [] if isinstance(field, dict)}
    if known_fields:
        unknown = sorted(name for name in _widget_fields(config) if name not in known_fields)
        if unknown:
            return {"ok": False, "reason": "unknown_field", "pending": [{"index": index, "fields": unknown, "allowedFields": sorted(known_fields)}]}
    _fill_missing_role_fields(config, chart_type, source)
    _apply_display_format(config, source)
    provided = {param.get("name"): param for param in _params_on(config) if param.get("name")}
    params, param_pending, option_failure = _complete_declared_params(
        provided,
        source,
        index,
        by_id,
        option_rows,
        utterance,
        fills,
        item.get("i") or item.get("id"),
        organization_choices,
        _saved_values_for_widget(stored_widgets, item, config.get("dataSource")),
    )
    if option_failure:
        return option_failure
    pending.extend(param_pending)
    config["dataSourceParams"] = params
    _strip_param_options_sources(params, by_id, skipped, item.get("i") or item.get("id"))
    chart = str(chart_type or "")
    _normalize_table_columns(config, chart)
    _normalize_editor_defaults(config, chart)
    _bind_scalar_calc_field(config)
    gaps = _editor_gaps(config, chart)
    stored = _stored_widget(stored_widgets, item)
    if gaps and _partial_same_binding(stored, config.get("dataSource"), chart_type):
        gaps = [gap for gap in gaps if _gap_was_submitted(submitted, gap)]
    if gaps:
        return {"ok": False, "reason": "incomplete_widget", "pending": [{"index": index, "chartType": chart_type, "missing": gaps}]}
    _normalize_overlay(config, chart)
    _note_dashboard_scroll(config, item, skipped)
    style, icon_failure = _canonicalize_single_style(config.get("singleStyle"), index)
    if icon_failure:
        return icon_failure
    if isinstance(style, dict):
        config["singleStyle"] = style
    if _partial_same_binding(stored, config.get("dataSource"), chart_type):
        layout.append({**item, "valueConfig": _partial_delta(submitted, config, fills, item)})
    else:
        layout.append(_label_widget({**item, "valueConfig": config}, config, source))
    return None


def _take_layout_item(item, index: int, by_id: dict, state: dict) -> dict | None:
    if not isinstance(item, dict):
        return {"ok": False, "reason": "layout", "pending": []}
    item = _coerce_widget_item(item)
    config = dict(item.get("valueConfig") or {})
    chart_type = config.get("chartType") or config.get("sceneWidgetType")
    if chart_type in SCENE_CHART_TYPES:
        state["skipped_scene"] = True
        return None
    if item.get("itemType") == "group" or item.get("type") == "group":
        state["lifted_groups"].append(item)
        return None
    if item.get("removed") is True:
        ident = item.get("i") or item.get("id")
        if not isinstance(ident, str) or not ident:
            return {"ok": False, "reason": "layout", "pending": []}
        state["removed_stubs"].append({"i": ident, "removed": True})
        return None
    if chart_type == "composedLineBar":
        composed = _prepare_composed_widget(
            item,
            config,
            by_id,
            index,
            state.get("option_rows"),
            state.get("utterance") or "",
            state.get("filled_params"),
            state.get("organization_choices"),
            state.get("stored_widgets"),
        )
        if composed["status"] == "fail":
            return composed["payload"]
        if composed["status"] == "pending":
            state["pending"].extend(composed["pending"])
            return None
        _note_dashboard_scroll(config, item, state["skipped"])
        state["skipped"].extend(composed.get("skipped") or [])
        state["layout"].append(composed["item"])
        return None
    identity = _identity_delta(item, state.get("stored_widgets"))
    if identity is not None:
        state["layout"].append(identity)
        return None
    if chart_type not in AI_CHART_TYPES:
        return {"ok": False, "reason": "chart_type", "pending": [{"index": index, "chartType": chart_type}]}
    return _take_datasource_widget(
        item,
        config,
        chart_type,
        index,
        by_id,
        state["pending"],
        state["layout"],
        state["skipped"],
        state.get("option_rows"),
        state.get("utterance") or "",
        state.get("filled_params"),
        state.get("organization_choices"),
        state.get("stored_widgets"),
    )


_SKIPPABLE_REQUIRED_GAPS = {
    "radar": {"radar"},
    "cardList": {"cardList.titleField", "cardList.leading.field"},
}


def _skippable_required_gap(failed: dict) -> dict | None:
    """显式缺雷达指标或卡片标题时跳过这一张，不让整份方案失败。省略这些键仍放行。"""
    if not isinstance(failed, dict) or failed.get("reason") != "incomplete_widget":
        return None
    pending = failed.get("pending") or []
    if len(pending) != 1 or not isinstance(pending[0], dict):
        return None
    chart = pending[0].get("chartType")
    missing = [item for item in pending[0].get("missing") or [] if isinstance(item, str)]
    allowed = _SKIPPABLE_REQUIRED_GAPS.get(chart)
    if not allowed or not any(item in allowed for item in missing):
        return None
    if chart == "cardList" and "cardList.titleField" not in missing:
        reason = "card-leading-required"
    elif chart == "cardList":
        reason = "card-title-required"
    else:
        reason = "radar-required"
    return {"reason": reason, "missing": missing}


def _filters_without_deletion(proposal: dict, skipped: list) -> dict:
    """[] 和 removed 都不删除筛选定义。空数组按没写处理。"""
    if "filters" not in proposal:
        return proposal
    filters = proposal.get("filters")
    if not isinstance(filters, list) or not filters:
        return {key: value for key, value in proposal.items() if key != "filters"}
    kept = []
    for filt in filters:
        if isinstance(filt, dict) and filt.get("removed") is True:
            skipped.append(
                {
                    "i": filt.get("id") or filt.get("key"),
                    "name": filt.get("name") or filt.get("key"),
                    "reason": "filter-remove-ignored",
                }
            )
            continue
        if isinstance(filt, dict):
            kept.append({key: value for key, value in filt.items() if key != "removed"})
        else:
            kept.append(filt)
    cleaned = dict(proposal)
    if kept:
        cleaned["filters"] = kept
    else:
        cleaned.pop("filters", None)
    return cleaned


def _pack_prepared_proposal(proposal: dict, briefs: list[dict], by_id: dict, state: dict) -> dict:
    for filt in proposal.get("filters") or []:
        if not isinstance(filt, dict):
            return {"ok": False, "reason": "filter", "pending": []}
        config = filt.get("inputConfig")
        _clean_written_input(
            config,
            by_id,
            state["skipped"],
            filt.get("id") or filt.get("key"),
            filt.get("name") or filt.get("key"),
            filter_param=True,
        )
        if isinstance(config, dict) and not config:
            filt.pop("inputConfig", None)
    from apps.operation_analysis.services.dashboard_widget_draft import moderate_widget_heights

    packed = preserve_placed_widgets(moderate_widget_heights(state["layout"]))
    _apply_default_source_geometry(packed)
    packed = [*packed, *state["removed_stubs"]]
    pending = list(state["pending"])
    isolated = [item for item in pending if isinstance(item, dict) and item.get("reason") == "required_param" and item.get("i")]
    if isolated and len(isolated) == len(pending):
        held = {item.get("i") for item in isolated}
        kept_widgets = [item for item in packed if (item.get("i") or item.get("id")) not in held]
        if kept_widgets:
            for ident in held:
                related = [item for item in isolated if item.get("i") == ident]
                skip = {
                    "i": ident,
                    "name": next((item.get("name") for item in packed if (item.get("i") or item.get("id")) == ident), None),
                    "reason": "param-required",
                    "missing": [item.get("name") for item in related if item.get("name")],
                }
                choices = next((item.get("choices") for item in related if item.get("choices")), None)
                if choices:
                    skip["choices"] = choices
                state["skipped"].append(skip)
            packed = kept_widgets
            pending = []
    if pending:
        payload = {"ok": False, "reason": "pending", "pending": pending, "proposal": {**proposal, "layout": packed}}
        if any(isinstance(item, dict) and item.get("reason") == "datasource_not_found" for item in pending):
            payload["sources"] = _source_index_for_missing(briefs, pending)
        if state.get("filled_params"):
            payload["filledParams"] = state["filled_params"]
        return payload
    actionable = [item for item in packed if item.get("removed") is not True]
    if state["skipped_scene"] and not actionable and not state["removed_stubs"] and not state["lifted_groups"]:
        return {"ok": False, "reason": "chart_type", "pending": []}
    proposal = _filters_without_deletion(proposal, state["skipped"])
    variable_issue = _check_data_variables(proposal, by_id)
    if variable_issue:
        return variable_issue
    result = {"ok": True, "proposal": _finish_proposal(proposal, packed, state["lifted_groups"]), "pending": []}
    if state["skipped"]:
        result["skipped"] = state["skipped"]
        blocking = [
            item
            for item in state["skipped"]
            if item.get("reason")
            not in {
                "dashboard-no-auto-scroll",
                "options-source-invalid",
                "static-options-invalid",
                "component-switch-unsupported",
                "component-switch-extra",
                "component-switch-control",
                "group-unmatched",
            }
        ]
        if blocking:
            result["pending"] = blocking
    if state.get("filled_params"):
        result["filledParams"] = state["filled_params"]
    return result


def _build_prepared_proposal(
    proposal: dict,
    briefs: list[dict],
    option_rows=None,
    utterance: str = "",
    organization_choices=None,
    stored_widgets=None,
    group_skips=None,
) -> dict:
    by_id = {brief.get("id"): brief for brief in briefs}
    state = {
        "pending": [],
        "layout": [],
        "lifted_groups": [],
        "removed_stubs": [],
        "skipped_scene": False,
        "skipped": [item for item in (group_skips or []) if isinstance(item, dict)],
        "option_rows": option_rows,
        "utterance": utterance or "",
        "filled_params": [],
        "organization_choices": organization_choices or [],
        "stored_widgets": stored_widgets or {},
    }
    deferred = []
    for index, item in enumerate(proposal.get("layout") or []):
        if isinstance(item, dict) and _duplicate_new_widget(item, state.get("stored_widgets") or {}, state.get("utterance") or ""):
            state["skipped"].append({"i": item.get("i") or item.get("id"), "name": item.get("name"), "reason": "duplicate-widget"})
            continue
        failed = _take_layout_item(item, index, by_id, state)
        if not failed:
            continue
        gap = _skippable_required_gap(failed) if isinstance(item, dict) else None
        if gap:
            state["skipped"].append(
                {
                    "i": item.get("i") or item.get("id"),
                    "name": item.get("name"),
                    "reason": gap["reason"],
                    "missing": gap["missing"],
                }
            )
            continue
        if _isolated_widget_failure(failed) and isinstance(item, dict):
            deferred.append((failed, item))
            continue
        return failed
    if deferred and not state["layout"] and not state["removed_stubs"] and not state["lifted_groups"]:
        return deferred[0][0]
    for failed, item in deferred:
        pending = failed.get("pending") or [{}]
        detail = pending[0] if isinstance(pending[0], dict) else {}
        skip = {
            "i": item.get("i") or item.get("id"),
            "name": item.get("name"),
            "reason": failed.get("reason") or "rejected",
            "missing": detail.get("missing") or detail.get("fields"),
        }
        field = detail.get("field") or ((detail.get("fields") or [None])[0] if isinstance(detail.get("fields"), list) else None)
        if field:
            skip["field"] = field
        if detail.get("allowedFields"):
            skip["allowedFields"] = detail.get("allowedFields")
        state["skipped"].append(skip)
    return _pack_prepared_proposal(proposal, briefs, by_id, state)


_AGAIN_RE = re.compile(r"再加|再来|另外加|再新增|再建")
_ISOLATED_WIDGET_REASONS = frozenset({"chart_type_mismatch", "unknown_field", "incomplete_widget", "param_value_rejected", "icon_key"})


def _duplicate_new_widget(item: dict, stored: dict, utterance: str) -> bool:
    ident = item.get("i") or item.get("id")
    if not isinstance(stored, dict) or (isinstance(ident, str) and ident in stored):
        return False
    name = str(item.get("name") or item.get("title") or "").strip()
    if not name or _AGAIN_RE.search(utterance or ""):
        return False
    return any(str((widget or {}).get("name") or "").strip() == name for widget in stored.values() if isinstance(widget, dict))


def _isolated_widget_failure(failed: dict) -> bool:
    return isinstance(failed, dict) and failed.get("reason") in _ISOLATED_WIDGET_REASONS


_ADD_WIDGET_RE = re.compile(r"加一张|再加|新建一张|新增一张|再建一张")
_ADD_GROUP_RE = re.compile(r"新建分组|加一个分组|新增分组|再建一个分组")


def _canvas_from_section(page_context, section_id: str) -> dict | None:
    if not isinstance(page_context, dict):
        return None
    for section in page_context.get("sections") or []:
        if not isinstance(section, dict) or section.get("id") != section_id:
            continue
        content = section.get("content")
        if not isinstance(content, str) or not content.strip().startswith("{"):
            return None
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict):
            return None
        return parsed
    return None


def _saved_param_entries(raw) -> list[dict]:
    """只留参数名、别名和非空值。空 value 不带上，避免页面合并时盖掉画布原值。"""
    entries = []
    for item in raw or []:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item.get("name"):
            continue
        if "value" not in item or _empty_param_value(item.get("value")):
            continue
        entry = {"name": item["name"], "value": item.get("value")}
        alias = item.get("alias_name")
        if isinstance(alias, str) and alias.strip():
            entry["alias_name"] = alias.strip()
        entries.append(entry)
    return entries


def _saved_source_entries(raw) -> list[dict]:
    sources = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        data_source = item.get("dataSource")
        raw_params = item.get("params") if "params" in item else item.get("dataSourceParams")
        params = _saved_param_entries(raw_params)
        if data_source in (None, "") and not params:
            continue
        entry = {"params": params}
        if data_source not in (None, ""):
            entry["dataSource"] = data_source
        sources.append(entry)
    return sources


def _canvas_geometry(item: dict) -> dict:
    geometry = {}
    for key in ("x", "y", "w", "h"):
        value = item.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        geometry[key] = value
    return geometry


def _canvas_widget_entry(item: dict) -> dict:
    """短名单和完整快照都收成同一份：编号、名称、几何基线、图表类型、数据源、已存参数。不带整份编辑配置。"""
    name = item.get("name") if isinstance(item.get("name"), str) else ""
    entry = {"i": item["i"], "name": name.strip(), **_canvas_geometry(item)}
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    chart = item.get("chartType") if isinstance(item.get("chartType"), str) else config.get("chartType")
    if isinstance(chart, str) and chart:
        entry["chartType"] = chart
    data_source = item.get("dataSource")
    if data_source in (None, ""):
        data_source = config.get("dataSource")
    if data_source not in (None, ""):
        entry["dataSource"] = data_source
    raw_params = item.get("params") if "params" in item else config.get("dataSourceParams")
    params = _saved_param_entries(raw_params)
    if params:
        entry["params"] = params
    raw_sources = item.get("sources") if "sources" in item else config.get("sources")
    sources = _saved_source_entries(raw_sources)
    if sources:
        entry["sources"] = sources
    for key in ("dimensionField", "valueField"):
        value = item.get(key) if item.get(key) not in (None, "") else config.get(key)
        if isinstance(value, str) and value:
            entry[key] = value
    return entry


def _targets_from_layout(layout) -> dict:
    widgets = []
    groups = []
    for item in layout or []:
        if not isinstance(item, dict):
            continue
        ident = item.get("i") or item.get("id")
        if not isinstance(ident, str) or not ident:
            continue
        name = item.get("name") if isinstance(item.get("name"), str) else ""
        if item.get("itemType") == "group" or item.get("type") == "group":
            groups.append({"i": ident, "name": name.strip()})
            continue
        copied = dict(item)
        copied["i"] = ident
        copied["name"] = name
        widgets.append(_canvas_widget_entry(copied))
    return {"widgets": widgets, "groups": groups}


_EDIT_STATE_TOO_LARGE = "仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。"


def edit_state_too_long_from_page_context(page_context) -> bool:
    """快照被换成这条固定提示句时为真。缺编号、current 和短名单都不是过长。"""
    if not isinstance(page_context, dict):
        return False
    for section in page_context.get("sections") or []:
        if not isinstance(section, dict) or section.get("id") != "dashboard-edit-state":
            continue
        content = section.get("content")
        return isinstance(content, str) and content.strip() == _EDIT_STATE_TOO_LARGE
    return False


def editing_dashboard_id_from_page_context(page_context) -> int | None:
    """当前已保存盘的编号。只读 dashboard-edit-state。短名单和过长提示句没有这个编号。"""
    snapshot = _canvas_from_section(page_context, "dashboard-edit-state")
    if not isinstance(snapshot, dict):
        return None
    value = snapshot.get("dashboardId")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _published_locked_mode(page_context) -> str | None:
    from apps.operation_analysis.services.analysis_ai_harness import DASHBOARD_LOCKED_MODES

    for section_id in ("dashboard-edit-state", "dashboard-canvas-targets"):
        payload = _canvas_from_section(page_context, section_id)
        if isinstance(payload, dict) and payload.get("mode") in DASHBOARD_LOCKED_MODES:
            return payload["mode"]
    return None


def _with_locked_mode(targets: dict, page_context) -> dict:
    mode = _published_locked_mode(page_context)
    if not mode:
        return targets
    return {**targets, "mode": mode}


def _copy_canvas_identity(targets: dict, source: dict) -> None:
    revision = source.get("canvasRevision")
    if isinstance(revision, int) and not isinstance(revision, bool):
        targets["canvasRevision"] = revision
    epoch = source.get("sessionEpoch")
    if isinstance(epoch, str) and epoch:
        targets["sessionEpoch"] = epoch
    request_turn = source.get("requestTurn")
    if isinstance(request_turn, int) and not isinstance(request_turn, bool):
        targets["requestTurn"] = request_turn


def dashboard_canvas_targets(page_context) -> dict | None:
    """从本轮页面状态抽出组件编号、名称、几何基线、数据源和已存参数。

    完整快照超过页面文字预算时会被换成提示句。短名单一直保留，优先用它。
    只读面的 mode 一并带上，编辑和查看不带，避免两份快照只因模式不同就对不上。
    """
    compact = _canvas_from_section(page_context, "dashboard-canvas-targets")
    if isinstance(compact, dict) and isinstance(compact.get("widgets"), list):
        targets = {"widgets": _canvas_entries(compact.get("widgets")), "groups": _canvas_entries(compact.get("groups"))}
        if compact.get("dashboardId") not in (None, "", "current"):
            targets["dashboardId"] = compact["dashboardId"]
            if isinstance(compact.get("lastWrite"), dict):
                targets["lastWrite"] = compact["lastWrite"]
        _copy_canvas_identity(targets, compact)
        return _with_locked_mode(targets, page_context)
    snapshot = _canvas_from_section(page_context, "dashboard-edit-state")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("layout"), list):
        return None
    targets = _targets_from_layout(snapshot.get("layout"))
    _copy_canvas_identity(targets, snapshot)
    compact = _canvas_from_section(page_context, "dashboard-canvas-targets")
    if isinstance(compact, dict):
        _copy_canvas_identity(targets, compact)
    return _with_locked_mode(targets, page_context)


def _canvas_entries(raw) -> list[dict]:
    entries = []
    for item in raw or []:
        if isinstance(item, dict) and isinstance(item.get("i"), str) and item.get("i"):
            entries.append(_canvas_widget_entry(item))
    return entries


def _entry_id(entry: dict) -> str:
    ident = entry.get("i") or entry.get("id")
    return ident if isinstance(ident, str) else ""


def _write_entry_id(entry: dict, ident: str) -> None:
    entry["i"] = ident
    if "id" in entry:
        entry["id"] = ident


def _compact_name(value) -> str:
    return compact_text(str(value or "").strip())


def _drop_shorter_names(items: list[dict]) -> list[dict]:
    kept = []
    for item in items:
        name = _compact_name(item.get("name"))
        covered = False
        for other in items:
            if other is item:
                continue
            longer = _compact_name(other.get("name"))
            if name and longer and name != longer and name in longer:
                covered = True
                break
        if not covered:
            kept.append(item)
    unique = []
    seen = set()
    for item in kept:
        if item["i"] in seen:
            continue
        seen.add(item["i"])
        unique.append(item)
    return unique


def _unique_named(items: list[dict], name: str, taken: set[str]):
    needle = _compact_name(name)
    if len(needle) < 2:
        return None
    hits = [item for item in items if item["i"] not in taken and _compact_name(item.get("name")) == needle]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        return "ambiguous"
    return None


def _named_hits(items: list[dict], utterance: str, taken: set[str]) -> list[dict]:
    text = compact_text(user_utterance(utterance))
    found = []
    for item in items:
        if item["i"] in taken:
            continue
        name = _compact_name(item.get("name"))
        if len(name) >= 2 and text and name in text:
            found.append(item)
    return _drop_shorter_names(found)


def _assign_ids(entries: list[dict], pool: list[dict], utterance: str, taken: set[str], *, pair_unnamed: bool, allow_new: bool):
    """把还没对上画布的项收成画布编号。返回 index 到编号；对不上时返回 miss。"""
    local = set(taken)
    resolved: dict[int, str] = {}
    unnamed: list[int] = []
    for index, entry in enumerate(entries):
        named = _unique_named(pool, entry.get("name"), local)
        if named == "ambiguous":
            return "miss"
        if isinstance(named, dict):
            resolved[index] = named["i"]
            local.add(named["i"])
            continue
        unnamed.append(index)
    if not unnamed:
        taken.update(local)
        return resolved
    hits = _named_hits(pool, utterance, local)
    if not hits:
        if allow_new:
            taken.update(local)
            return resolved
        return "miss"
    if pair_unnamed and len(hits) == len(unnamed):
        for index, hit in zip(unnamed, hits):
            resolved[index] = hit["i"]
            local.add(hit["i"])
        taken.update(local)
        return resolved
    if not pair_unnamed and len(unnamed) == 1 and len(hits) == 1:
        resolved[unnamed[0]] = hits[0]["i"]
        local.add(hits[0]["i"])
        taken.update(local)
        return resolved
    return "miss"


def _has_chart_type(entry: dict) -> bool:
    """新组件可以把图表类型写在 type。已有组件编号的校验不看这个字段。"""
    config = entry.get("valueConfig") if isinstance(entry.get("valueConfig"), dict) else {}
    chart = config.get("chartType") or entry.get("chartType")
    if isinstance(chart, str) and chart:
        return True
    return _is_ai_chart_type(config.get("type")) or _is_ai_chart_type(entry.get("type"))


def _canvas_miss(widgets: list[dict], groups: list[dict]) -> dict:
    return {
        "ok": False,
        "reason": "canvas_target",
        "pending": [],
        "widgets": [{"i": item["i"], "name": item.get("name") or ""} for item in widgets],
        "groups": [{"i": item["i"], "name": item.get("name") or ""} for item in groups],
    }


def _proposal_group_rows(proposal: dict) -> list[dict]:
    groups = proposal.get("groups")
    if not isinstance(groups, list):
        return []
    return [item for item in groups if isinstance(item, dict)]


def _layout_group_rows(proposal: dict) -> list[dict]:
    """写在 layout 里的分组也会被收进 groups。名称和编号都算这次方案里的分组。"""
    rows = []
    for item in proposal.get("layout") or []:
        if not isinstance(item, dict) or item.get("removed") is True:
            continue
        if item.get("itemType") != "group" and item.get("type") != "group":
            continue
        ident = _entry_id(item)
        if ident:
            rows.append({"i": ident, "name": item.get("name") or ""})
    return rows


def _group_name_pool(canvas_groups: list[dict], proposal_groups: list[dict]) -> list[dict]:
    """名称对上画布上已有分组，或这次方案里新建、改名的分组。"""
    pool = [item for item in canvas_groups if item.get("i")]
    for item in proposal_groups:
        if item.get("removed") is True:
            continue
        ident = _entry_id(item)
        if not ident:
            continue
        pool.append({"i": ident, "name": item.get("name") or ""})
    return pool


def _rewrite_group_ref(value, canvas_groups: list[dict], proposal_group_ids: set[str], name_pool: list[dict]):
    if not isinstance(value, str) or not value or value in proposal_group_ids:
        return value
    if any(item["i"] == value for item in canvas_groups):
        return value
    named = _unique_named(name_pool, value, set())
    if isinstance(named, dict):
        return named["i"]
    if named == "ambiguous":
        needle = _compact_name(value)
        ids = {item["i"] for item in name_pool if item.get("i") and _compact_name(item.get("name")) == needle}
        if len(ids) == 1:
            return next(iter(ids))
    return value


def _moved_group_ids(before, after) -> dict[str, str]:
    """分组编号被对上画布上已有分组时，记下改写前的编号。"""
    moved = {}
    if not isinstance(before, list) or not isinstance(after, list):
        return moved
    for old, new in zip(before, after):
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        old_id = _entry_id(old)
        new_id = _entry_id(new)
        if old_id and new_id and old_id != new_id:
            moved[old_id] = new_id
    return moved


def _resolve_widget_group_refs(proposal: dict, canvas_groups: list[dict]) -> list[dict]:
    """把写成唯一分组名称的 groupId 改成编号。对不上的去掉，并记一笔没有进组。"""
    rows = [*_proposal_group_rows(proposal), *_layout_group_rows(proposal)]
    proposal_group_ids = {_entry_id(item) for item in rows if _entry_id(item)}
    known_ids = {item["i"] for item in canvas_groups if item.get("i")} | proposal_group_ids
    name_pool = _group_name_pool(canvas_groups, rows)
    skips = []
    for item in proposal.get("layout") or []:
        if not isinstance(item, dict) or "groupId" not in item or item.get("removed") is True:
            continue
        if item.get("itemType") == "group" or item.get("type") == "group":
            continue
        item["groupId"] = _rewrite_group_ref(item.get("groupId"), canvas_groups, proposal_group_ids, name_pool)
        value = item.get("groupId")
        if not isinstance(value, str) or not value or value in known_ids:
            continue
        item.pop("groupId", None)
        name = item.get("name") if isinstance(item.get("name"), str) else ""
        skips.append({"i": _entry_id(item), "name": name, "reason": "group-unmatched"})
    return skips


def _write_assigned_ids(entries: list, assigned, *, require) -> str | None:
    if assigned == "miss":
        return "miss"
    for index, item in enumerate(entries):
        if index in assigned:
            _write_entry_id(item, assigned[index])
        elif require and not require(item):
            return "miss"
    return None


def _retarget_canvas_proposal(proposal: dict, canvas: dict, utterance: str) -> dict | None:
    """删改对上画布上已有的组件和分组。对不上就不改画布。新组件仍用方案里的编号。"""
    widgets = _canvas_entries(canvas.get("widgets"))
    groups = _canvas_entries(canvas.get("groups"))
    widget_ids = {item["i"] for item in widgets}
    group_ids = {item["i"] for item in groups}
    layout = [dict(item) if isinstance(item, dict) else item for item in proposal.get("layout") or []]
    next_groups = None
    if isinstance(proposal.get("groups"), list):
        next_groups = [dict(item) if isinstance(item, dict) else item for item in proposal["groups"]]
    taken_widgets: set[str] = set()
    taken_groups: set[str] = set()
    for item in layout:
        if isinstance(item, dict) and item.get("removed") is True:
            token = _entry_id(item)
            if token in widget_ids:
                taken_widgets.add(token)
            elif token in group_ids:
                taken_groups.add(token)
    if isinstance(next_groups, list):
        for item in next_groups:
            if isinstance(item, dict) and item.get("removed") is True and _entry_id(item) in group_ids:
                taken_groups.add(_entry_id(item))

    unknown_removed = [
        item
        for item in layout
        if isinstance(item, dict) and item.get("removed") is True and _entry_id(item) not in widget_ids and _entry_id(item) not in group_ids
    ]
    if unknown_removed:
        assigned = _assign_ids(unknown_removed, widgets, utterance, taken_widgets, pair_unnamed=True, allow_new=False)
        if assigned == "miss":
            assigned = _assign_ids(unknown_removed, groups, utterance, taken_groups, pair_unnamed=True, allow_new=False)
        if _write_assigned_ids(unknown_removed, assigned, require=None) == "miss":
            return _canvas_miss(widgets, groups)

    group_rows = [item for item in next_groups or [] if isinstance(item, dict)]
    unknown_group_removed = [item for item in group_rows if item.get("removed") is True and _entry_id(item) not in group_ids]
    if unknown_group_removed:
        assigned = _assign_ids(unknown_group_removed, groups, utterance, taken_groups, pair_unnamed=True, allow_new=False)
        if _write_assigned_ids(unknown_group_removed, assigned, require=None) == "miss":
            return _canvas_miss(widgets, groups)

    unknown_group_edits = [item for item in group_rows if item.get("removed") is not True and _entry_id(item) not in group_ids]
    if unknown_group_edits:
        allow_utterance = _ADD_GROUP_RE.search(user_utterance(utterance)) is None
        assigned = _assign_ids(
            unknown_group_edits,
            groups,
            utterance if allow_utterance else "",
            taken_groups,
            pair_unnamed=False,
            allow_new=True,
        )
        if _write_assigned_ids(unknown_group_edits, assigned, require=lambda item: _compact_name(item.get("name"))) == "miss":
            return _canvas_miss(widgets, groups)

    unknown_widget_edits = [
        item
        for item in layout
        if isinstance(item, dict)
        and item.get("removed") is not True
        and _entry_id(item) not in widget_ids
        and _entry_id(item) not in group_ids
        and item.get("itemType") != "group"
        and item.get("type") != "group"
    ]
    if unknown_widget_edits:
        canvas_names = {_compact_name(item.get("name")) for item in widgets if _compact_name(item.get("name"))}
        pending = []
        for item in unknown_widget_edits:
            name = _compact_name(item.get("name"))
            if name and name not in canvas_names and _has_chart_type(item):
                continue
            pending.append(item)
        if pending:
            allow_utterance = _ADD_WIDGET_RE.search(user_utterance(utterance)) is None
            assigned = _assign_ids(
                pending,
                widgets,
                utterance if allow_utterance else "",
                taken_widgets,
                pair_unnamed=False,
                allow_new=True,
            )
            if _write_assigned_ids(pending, assigned, require=_has_chart_type) == "miss":
                return _canvas_miss(widgets, groups)

    moved = _moved_group_ids(proposal.get("groups"), next_groups)
    for item in layout:
        if isinstance(item, dict) and item.get("groupId") in moved:
            item["groupId"] = moved[item["groupId"]]
    proposal["layout"] = layout
    if next_groups is not None:
        proposal["groups"] = next_groups
    proposal["_group_membership_skips"] = _resolve_widget_group_refs(proposal, groups)
    return None


_OPS_ANALYSIS_CLIENT = "ops-analysis"


def operable_organization_choices(username: str, domain: str) -> list[dict]:
    """页面组织控件能选的节点。运营分析模块管理员或审计员用模块树，否则用自己的组织树。"""
    from apps.system_mgmt.models import User
    from apps.system_mgmt.nats.auth import build_user_authorization_context

    user = User.objects.filter(username=username, domain=domain).first()
    if user is None:
        return []
    context = build_user_authorization_context(user)
    roles = context.get("roles") or []
    privileged = f"{_OPS_ANALYSIS_CLIENT}--module_admin" in roles or f"{_OPS_ANALYSIS_CLIENT}--module_auditor" in roles
    module_tree = context.get("module_group_tree") or []
    tree = module_tree if privileged and module_tree else (context.get("group_tree") or [])
    choices = []
    seen = set()

    def visit(nodes):
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            if node.get("hasAuth"):
                try:
                    value = int(node.get("id"))
                except (TypeError, ValueError):
                    value = 0
                name = node.get("name")
                if value > 0 and value not in seen:
                    seen.add(value)
                    choices.append({"label": "" if name in (None, "") else str(name), "value": value})
            visit(node.get("subGroups"))

    visit(tree)
    return choices


def _organization_choices_for_caller(user_info) -> list[dict]:
    if not isinstance(user_info, dict):
        return []
    username = user_info.get("user") or user_info.get("username")
    domain = user_info.get("domain")
    if not isinstance(username, str) or not username.strip() or not isinstance(domain, str) or not domain.strip():
        return []
    return operable_organization_choices(username.strip(), domain.strip())


_CN_COUNT = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_WIDGET_COUNT_RE = re.compile(
    r"(?<!第)(?:(?P<add>加|再加|新增|增加|添加)\s*)?(?P<num>\d+|[一二两三四五六七八九十])\s*[个张幅]" r"(?:\s*(?P<widget>折线|柱状|饼|雷达|排行|表格|图表|组件|卡片|图|表))?"
)
_EXPLICIT_SOURCE_ID_RE = re.compile(r"(?:数据源|编号|(?<![A-Za-z])id(?![A-Za-z]))\s*[:：]?\s*(\d+)", re.I)
_CANVAS_BASELINE_TTL = 12 * 60 * 60
_SQL_MARK_RE = re.compile(r"select\s+.+?\sfrom\s", re.I)
_ORIGIN_LOCATION_RE = re.compile(
    r"https?://|\b\d{1,3}(?:\.\d{1,3}){3}\b|(?<![\w])[\w.-]+:\d{2,5}(?![\w])|[A-Za-z][\w.-]*/[A-Za-z0-9_][\w./-]*",
    re.I,
)
_BARE_PICK_RE = re.compile(r"^(?:[1-9]\d?|第[1-9]\d?个|第[一二三四五六七八九十]个|第一个|第二个|第三个)$")
_ORDINAL_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "七": 6, "八": 7, "九": 8, "十": 9}


def _brief_labels(brief: dict) -> list[str]:
    return [str(item).strip() for item in brief.get("namespaces") or [] if str(item).strip()]


def _mentioned_brief_labels(text: str, briefs: list[dict]) -> set[str]:
    found = set()
    for brief in briefs:
        for label in _brief_labels(brief):
            if label and label in text:
                found.add(label)
    return {label for label in found if not any(label != other and label in other for other in found)}


def _unique_briefs(rows: list[dict]) -> list[dict]:
    seen = set()
    unique = []
    for row in rows:
        source_id = row.get("id")
        if source_id in seen:
            continue
        seen.add(source_id)
        unique.append(row)
    unique.sort(key=lambda item: item.get("id") or 0)
    return unique


def _explicit_source_ids(text: str) -> set[int]:
    """「数据源 10」「编号 10」才是点名。原话里的日期和数量不算编号。"""
    return {int(match.group(1)) for match in _EXPLICIT_SOURCE_ID_RE.finditer(str(text or ""))}


def _names_in_text(rows: list[dict], utterance: str) -> list[dict]:
    named = [row for row in rows if str(row.get("name") or "") and str(row["name"]) in utterance]
    return [
        row
        for row in named
        if not any(row is not other and str(row.get("name")) in str(other.get("name")) and str(other.get("name")) in utterance for other in named)
    ]


def utterance_supplies_origin(text: str) -> bool:
    """原话里有网址、IP、主机端口或 SQL。单独的「字母/字母」不是地址，也不算接口。"""
    raw = str(text or "")
    if _SQL_MARK_RE.search(raw):
        return True
    for match in _ORIGIN_LOCATION_RE.finditer(raw):
        token = match.group(0)
        if "/" in token and token.count("/") == 1 and "_" not in token:
            continue
        return True
    return False


def specified_origin_matches(text: str, briefs: list[dict]) -> list[dict] | None:
    """用户原话给出了能定位来源的内容时，返回对上的已有源。没有这种内容时返回 None，表示模糊场景。"""
    utterance = str(text or "")
    rows = [item for item in briefs if isinstance(item, dict) and item.get("id") is not None]
    if not utterance.strip() or not rows:
        return None
    specified = False
    found = []
    apis = []
    for row in rows:
        api = str(row.get("rest_api") or "").strip()
        if api and api in utterance:
            apis.append(row)
    labels = _mentioned_brief_labels(utterance, rows)
    if apis and (labels or not any(_brief_labels(row) for row in apis)):
        specified = True
        if labels:
            found.extend(row for row in apis if set(_brief_labels(row)) & labels)
        else:
            found.extend(apis)
    elif apis:
        specified = True
        found.extend(apis)
    paths = []
    for row in rows:
        query = str(row.get("query") or "").strip()
        if query.startswith("/") and len(query) > 1 and query in utterance:
            paths.append(row)
    if paths:
        specified = True
        longest = max(len(str(row.get("query") or "").strip()) for row in paths)
        found.extend(row for row in paths if len(str(row.get("query") or "").strip()) == longest)
    sql_hits = []
    if _SQL_MARK_RE.search(utterance):
        specified = True
        folded = " ".join(utterance.split())
        for row in rows:
            stored = " ".join(str(row.get("sql") or row.get("query") or "").split())
            if stored.startswith("/"):
                continue
            if stored and stored in folded:
                sql_hits.append(row)
        found.extend(sql_hits)
    if not sql_hits:
        for row in rows:
            address = str(row.get("address") or "").strip().rstrip("/")
            if address and address in utterance:
                specified = True
                found.append(row)
    index = str(utterance)
    for row in rows:
        stored_index = str(row.get("index") or "").strip()
        if stored_index and stored_index in index and ("查询" in utterance or "{" in utterance):
            specified = True
            found.append(row)
    if not specified:
        names = _names_in_text(rows, utterance)
        if not names:
            return None
        groups: dict[str, list[dict]] = {}
        for row in names:
            groups.setdefault(str(row["name"]), []).append(row)
        if len(groups) > 1 and all(len(group) == 1 for group in groups.values()):
            return None
        found.extend(names)
    return _unique_briefs(found)


def _ordinal_index(text: str) -> int | None:
    compact = "".join(str(text or "").split())
    if not _BARE_PICK_RE.fullmatch(compact):
        return None
    if compact.isdigit():
        return int(compact) - 1
    digits = re.search(r"\d+", compact)
    if digits:
        return int(digits.group(0)) - 1
    for name, index in _ORDINAL_INDEX.items():
        if name in compact:
            return index
    return None


def utterance_selects_source(text: str, candidates: list[dict]) -> dict | None:
    """只有用户这一句对上编号、全名或「第一个」才算选定。"""
    if not candidates:
        return None
    ordinal = _ordinal_index(text)
    if ordinal is not None:
        if 0 <= ordinal < len(candidates):
            return candidates[ordinal]
        return None
    utterance = str(text or "")
    by_name = _names_in_text(candidates, utterance)
    explicit_ids = _explicit_source_ids(utterance)
    by_id = []
    for row in candidates:
        try:
            number = int(row.get("id"))
        except (TypeError, ValueError):
            continue
        if number in explicit_ids:
            by_id.append(row)
    if len(by_name) == 1:
        return by_name[0]
    if len(by_id) == 1 and not by_name:
        return by_id[0]
    if len(by_name) == 1 and len(by_id) == 1 and by_name[0].get("id") == by_id[0].get("id"):
        return by_name[0]
    return None


def origin_decision(context: str, current: str, briefs: list[dict]) -> dict:
    matches = specified_origin_matches(context, briefs)
    if matches is None:
        return {"status": "vague", "matches": [], "selected": None}
    if not matches:
        return {"status": "open", "matches": [], "selected": None}
    selected = utterance_selects_source(current, matches) or utterance_selects_source(context, matches)
    if len(matches) == 1:
        return {"status": "single", "matches": matches, "selected": matches[0]}
    if selected is not None:
        return {"status": "selected", "matches": matches, "selected": selected}
    return {"status": "wait", "matches": matches, "selected": None}


def requested_widget_count(text: str) -> int:
    """只统计要新增的组件。「3个级别」这类数据内容里的数量不算。"""
    numbers = []
    for match in _WIDGET_COUNT_RE.finditer(str(text or "")):
        if not match.group("add") and not match.group("widget"):
            continue
        raw = match.group("num")
        numbers.append(int(raw) if raw.isdigit() else _CN_COUNT.get(raw, 1))
    if numbers:
        return sum(numbers)
    return 1


def _widget_source_id(item: dict):
    config = item.get("valueConfig") if isinstance(item.get("valueConfig"), dict) else {}
    raw = item.get("dataSource")
    if raw in (None, ""):
        raw = config.get("dataSource")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def align_selected_proposal(proposal: dict, canvas, selected: dict, matches: list[dict], count: int, prior_ids: set[str] | None = None) -> dict:
    """选定后按用户要求的数量改询问前误写入的候选组件。prior_ids 是等待时画布上已有的编号。"""
    match_ids = {item.get("id") for item in matches}
    selected_id = selected.get("id")
    canvas_widgets = []
    for item in (canvas or {}).get("widgets") or []:
        if not isinstance(item, dict) or not isinstance(item.get("i"), str) or _widget_source_id(item) not in match_ids:
            continue
        if prior_ids is not None and item["i"] in prior_ids:
            continue
        canvas_widgets.append(item)
    layout = [item for item in proposal.get("layout") or [] if isinstance(item, dict)]
    templates = [item for item in layout if item.get("removed") is not True]
    template = templates[0] if templates else {"valueConfig": {"chartType": "line"}}
    kept = canvas_widgets[:count]
    extras = canvas_widgets[count:]
    fresh = []
    for widget in kept:
        copied = json.loads(json.dumps(template))
        copied["i"] = widget["i"]
        copied.pop("removed", None)
        config = dict(copied.get("valueConfig") or {})
        config["dataSource"] = selected_id
        copied["valueConfig"] = config
        fresh.append(copied)
    need = max(count - len(kept), 0)
    added = 0
    canvas_ids = {item.get("i") for item in canvas_widgets}
    for item in templates:
        if added >= need:
            break
        ident = item.get("i")
        if isinstance(ident, str) and ident in canvas_ids:
            continue
        copied = json.loads(json.dumps(item))
        copied.pop("removed", None)
        config = dict(copied.get("valueConfig") or {})
        config["dataSource"] = selected_id
        copied["valueConfig"] = config
        fresh.append(copied)
        added += 1
    for widget in extras:
        fresh.append({"i": widget["i"], "removed": True})
    updated = dict(proposal)
    updated["layout"] = fresh
    return updated


def _canvas_baseline_key(conversation_key: str, user_info) -> str:
    identity = user_info if isinstance(user_info, dict) else {}
    user = str(identity.get("user") or identity.get("username") or "")
    team = str(identity.get("team") or "")
    material = "\0".join((str(conversation_key or ""), user, team))
    return f"operation_analysis:dashboard_origin_canvas:{hashlib.sha256(material.encode()).hexdigest()}"


def _canvas_ids(canvas) -> list[str]:
    ids = []
    for item in (canvas or {}).get("widgets") or []:
        if isinstance(item, dict) and isinstance(item.get("i"), str) and item["i"]:
            ids.append(item["i"])
    return ids


def _remember_canvas_baseline(conversation_key: str, user_info, canvas) -> None:
    """记下第一次等待选定时画布上的组件编号。之后新出现的才是误写入。"""
    if not str(conversation_key or "").strip():
        return
    from django.core.cache import cache

    key = _canvas_baseline_key(conversation_key, user_info)
    try:
        if cache.get(key) is not None:
            return
        cache.set(key, _canvas_ids(canvas), _CANVAS_BASELINE_TTL)
    except Exception as exc:
        logger.error("event=dashboard_origin_canvas_store_failed failed_stage=cache error_type=%s", type(exc).__name__)


def _recall_canvas_baseline(conversation_key: str, user_info) -> set[str] | None:
    if not str(conversation_key or "").strip():
        return None
    from django.core.cache import cache

    try:
        value = cache.get(_canvas_baseline_key(conversation_key, user_info))
    except Exception as exc:
        logger.error("event=dashboard_origin_canvas_load_failed failed_stage=cache error_type=%s", type(exc).__name__)
        return None
    if not isinstance(value, list):
        return None
    return {item for item in value if isinstance(item, str) and item}


_IDENTITY_KEYS = {"i", "id", "name", "title", "description", "x", "y", "w", "h", "groupId", "valueConfig"}


def _identity_delta(item: dict, stored_widgets) -> dict | None:
    """已有组件只改标题、尺寸或分组时，不要求再写图表类型，也不补空的 valueConfig。"""
    if not isinstance(item, dict) or not isinstance(stored_widgets, dict):
        return None
    ident = item.get("i") or item.get("id")
    if not isinstance(ident, str) or not ident or ident not in stored_widgets:
        return None
    config = item.get("valueConfig")
    if isinstance(config, dict) and config:
        return None
    if any(key not in _IDENTITY_KEYS for key in item):
        return None
    prepared = {"i": ident}
    if "title" in item:
        prepared["name"] = item["title"]
    for key in ("name", "description", "x", "y", "w", "h", "groupId"):
        if key in item:
            prepared[key] = item[key]
    return prepared


def prepare_dashboard_proposal(
    proposal: dict,
    briefs: list[dict],
    option_rows=None,
    utterance: str = "",
    canvas=None,
    user_info=None,
    current_utterance: str = "",
    conversation_key: str = "",
) -> dict:
    """补全固定参数并校验方案。参数值按该参数自己的选项核对，不预览图表数据。"""
    from apps.operation_analysis.services.analysis_ai_harness import DASHBOARD_LOCKED_MODES

    if isinstance(canvas, dict) and canvas.get("mode") in DASHBOARD_LOCKED_MODES:
        return {"ok": False, "reason": "dashboard_locked", "pending": []}
    if not isinstance(proposal, dict) or proposal.get("schemaVersion") != SCHEMA_VERSION:
        return {"ok": False, "reason": "schema", "pending": []}
    if not isinstance(proposal.get("layout"), list):
        return {"ok": False, "reason": "layout", "pending": []}
    decision = origin_decision(utterance or "", current_utterance or utterance or "", briefs)
    if decision["status"] == "wait":
        _remember_canvas_baseline(conversation_key, user_info, canvas)
        missing = [f"{item.get('name')}：{item.get('query') or item.get('rest_api') or ''}" for item in decision["matches"]]
        return {"ok": False, "reason": "awaiting_choice", "pending": [{"missing": missing}]}
    if decision["status"] == "selected" and len(decision["matches"]) > 1:
        proposal = align_selected_proposal(
            proposal,
            canvas,
            decision["selected"],
            decision["matches"],
            requested_widget_count(utterance or current_utterance or ""),
            _recall_canvas_baseline(conversation_key, user_info),
        )
    if "filters" in proposal and not isinstance(proposal.get("filters"), list):
        return {"ok": False, "reason": "filter", "pending": []}
    if "groups" in proposal and (not isinstance(proposal.get("groups"), list) or any(not isinstance(group, dict) for group in proposal["groups"])):
        return {"ok": False, "reason": "group", "pending": []}
    stored_widgets = {}
    if isinstance(canvas, dict):
        missed = _retarget_canvas_proposal(proposal, canvas, utterance or "")
        if missed:
            return missed
        stored_widgets = {item["i"]: item for item in _canvas_entries(canvas.get("widgets"))}
    else:
        proposal["_group_membership_skips"] = _resolve_widget_group_refs(proposal, [])
    group_skips = proposal.pop("_group_membership_skips", [])
    return _build_prepared_proposal(
        proposal,
        briefs,
        option_rows,
        utterance or "",
        organization_choices=_organization_choices_for_caller(user_info),
        stored_widgets=stored_widgets,
        group_skips=group_skips,
    )


class _OptionQueryRequest:
    """给选项查询补上调用方身份。没有浏览器请求时，用已经核过的用户信息。"""

    def __init__(self, user_info: dict):
        self.user = SimpleNamespace(
            username=user_info.get("user") or "",
            domain=user_info.get("domain") or "",
            permission=user_info.get("permission") if isinstance(user_info.get("permission"), dict) else {},
            group_tree=user_info.get("group_tree") if isinstance(user_info.get("group_tree"), list) else [],
            is_superuser=bool(user_info.get("is_superuser")),
            locale=user_info.get("locale"),
            timezone=user_info.get("timezone"),
        )
        team = user_info.get("team")
        self.COOKIES = {
            "current_team": "" if team is None else str(team),
            "include_children": "1" if user_info.get("include_children") else "0",
        }


def _rows_from_query_payload(payload):
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict) or payload.get("result") is False:
        return None
    data = payload.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("list", "items", "results"):
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
    return None


def _query_identity(user_info: dict) -> dict:
    return {
        "user": user_info.get("user"),
        "domain": user_info.get("domain"),
        "team": user_info.get("team"),
        "include_children": bool(user_info.get("include_children")),
        "is_superuser": bool(user_info.get("is_superuser")),
        "group_tree": user_info.get("group_tree") if isinstance(user_info.get("group_tree"), list) else [],
        "permission": user_info.get("permission") if isinstance(user_info.get("permission"), dict) else {},
    }


def load_declared_option_rows(source_id, source_ref, query, *, team_id, user_info):
    """按参数声明的选项源取行。查不到就返回 None，不拿别的接口的 id 顶上。"""
    info = user_info if isinstance(user_info, dict) else {}
    if not info.get("user") or not info.get("team"):
        return None
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
    from apps.operation_analysis.services.option_source_identity import RESOLVED, resolve_option_source

    ref_value = source_ref.get("value") if isinstance(source_ref, dict) else source_ref
    try:
        numeric_id = int(source_id) if source_id not in (None, "") else None
    except (TypeError, ValueError):
        numeric_id = None
    resolved = resolve_option_source(
        source_id=numeric_id,
        source_ref=ref_value if isinstance(ref_value, str) else None,
        current_team=team_id,
        is_superuser=bool(info.get("is_superuser")),
    )
    if resolved.get("status") != RESOLVED:
        return None
    instance = DataSourceAPIModel.objects.filter(pk=resolved["id"]).first()
    if instance is None or instance.source_type != DataSourceAPIModel.SOURCE_TYPE_NATS or not instance.rest_api:
        return None
    if "/" not in instance.rest_api:
        namespace, path = "default", instance.rest_api
    else:
        namespace, path = instance.rest_api.split("/", 1)
    params = {key: value for key, value in (query or {}).items() if key != "user_info"}
    params["user_info"] = _query_identity(info)
    try:
        if os.getenv("IS_LOCAL_RPC", "0") == "1" and namespace in _LOCAL_OPTION_MODULES:
            from apps.rpc.base import AppClient

            payload = AppClient(_LOCAL_OPTION_MODULES[namespace]).run(path, **params)
        else:
            from apps.operation_analysis.common.get_nats_source_data import GetNatsData

            payload = GetNatsData(
                namespace=namespace,
                path=path,
                namespace_list=list(instance.namespaces.all()),
                params=params,
                request=_OptionQueryRequest(info),
                param_specs=instance.params if isinstance(instance.params, list) else [],
            ).get_data()
    except Exception as exc:
        logger.warning(
            "event=dashboard_option_rows_failed source_id=%s error_type=%s",
            resolved.get("id"),
            type(exc).__name__,
        )
        return None
    return _rows_from_query_payload(payload)


def _preset_ask_choices(declared: dict) -> list[dict] | None:
    """没有静态选项时，时间范围和日期范围用页面固定预设。有静态选项时不用这份。"""
    if declared.get("type") == "timeRange":
        return list(TIME_RANGE_ASK_CHOICES)
    if declared.get("type") == "dateRange":
        return list(DATE_RANGE_ASK_CHOICES)
    return None


def _shown_choices(choices: list[dict]) -> tuple[list[dict], bool]:
    shown = []
    truncated = False
    for choice in choices or []:
        if not isinstance(choice, dict) or choice.get("value") in (None, ""):
            continue
        if len(shown) >= _OPTION_CHOICE_LIMIT:
            truncated = True
            break
        shown.append({"label": "" if choice.get("label") in (None, "") else str(choice.get("label")), "value": choice.get("value")})
    return shown, truncated


def _param_control(declared: dict) -> str:
    config = declared.get("inputConfig") if isinstance(declared.get("inputConfig"), dict) else {}
    control = config.get("control")
    return control if isinstance(control, str) else ""


def _ask_choices(declared: dict, params: list, option_rows, organization_choices=None) -> tuple[list[dict] | None, str | None]:
    """询问用的选项。动态选项读得到才带上；上游还空则只标 missingUpstream。"""
    if _param_control(declared) == "organization":
        return list(organization_choices or []), None
    static = static_param_choices(declared)
    if static:
        return static, None
    presets = _preset_ask_choices(declared)
    if presets is not None:
        return presets, None
    source = _declared_option_source(declared)
    if source.get("type") != "dynamic":
        return [], None
    by_name = {item.get("name"): item for item in params if isinstance(item, dict)}
    query = {}
    for _key, ref in _upstream_refs(source).items():
        upstream = by_name.get(ref)
        upstream_value = upstream.get("value") if isinstance(upstream, dict) else None
        if _empty_param_value(upstream_value):
            return None, ref
        query[_key] = upstream_value
    choices = _load_option_choices(source, query, option_rows) or []
    return choices, None


def static_param_choices(declared: dict) -> list[dict]:
    """选项只来自参数自己的静态声明，不按数据源名字分支。"""
    config = declared.get("inputConfig") if isinstance(declared.get("inputConfig"), dict) else {}
    source = config.get("optionsSource") if isinstance(config.get("optionsSource"), dict) else {}
    if source.get("type") != "static":
        return []
    choices = []
    for item in source.get("staticItems") or []:
        if isinstance(item, dict) and item.get("value") not in (None, ""):
            choices.append({"label": str(item.get("label") or item.get("value")), "value": item.get("value")})
    return choices


VISIBLE_BRIEF_LIMIT = 500


def _namespace_labels(source) -> list[str]:
    """检索只用命名空间的名称和编码，不带账号或密码。"""
    relation = getattr(source, "namespaces", None)
    if relation is None:
        return []
    labels = []
    for item in relation.all():
        for value in (getattr(item, "name", ""), getattr(item, "namespace", "")):
            text = str(value or "").strip()
            if text and text not in labels:
                labels.append(text)
    return labels


def _stored_source_address(source) -> str:
    """判断用的地址。不带账号和密码。"""
    source_type = getattr(source, "source_type", "") or ""
    config = source.connection_config if isinstance(getattr(source, "connection_config", None), dict) else {}
    if source_type == "prometheus":
        return _address_without_userinfo(config.get("url") or "")
    if source_type == "rest_api":
        return _address_without_userinfo(config.get("base_url") or config.get("url") or "")
    connection = getattr(source, "connection", None)
    if connection is None:
        return ""
    from apps.operation_analysis.services.dashboard_datasource_acquisition import _address_text, _decrypt

    return _address_without_userinfo(_address_text(connection.connection_type, _decrypt(connection.config or {})))


def list_visible_briefs(team_id: int, group_ids: list[int] | None = None) -> list[dict]:
    from django.db.models import Q

    from apps.operation_analysis.common.datasource_visibility import expand_datasource_org_query
    from apps.operation_analysis.models.datasource_models import DataSourceAPIModel

    ids = []
    for item in group_ids or [team_id]:
        if type(item) is int and item > 0 and item not in ids:
            ids.append(item)
    if not ids:
        return []
    if len(ids) == 1:
        membership = Q(groups__contains=ids[0])
    else:
        membership = Q()
        for gid in ids:
            membership |= Q(groups__contains=gid)
    briefs = []
    visible = expand_datasource_org_query(membership, include_all_builtins=False)
    queryset = (
        DataSourceAPIModel.objects.filter(visible)
        .select_related("connection")
        .only(
            "id",
            "name",
            "desc",
            "chart_type",
            "params",
            "field_schema",
            "rest_api",
            "source_type",
            "query_config",
            "connection_config",
            "connection_overrides",
            "connection",
        )
        .prefetch_related("tag", "namespaces")
        .order_by("id")[:VISIBLE_BRIEF_LIMIT]
    )
    for source in queryset:
        brief = brief_from_source(
            {
                "id": source.id,
                "name": source.name,
                "desc": source.desc,
                "tags": [tag.name for tag in source.tag.all()],
                "chart_type": source.chart_type or [],
                "params": source.params or [],
                "field_schema": source.field_schema or [],
                "rest_api": source.rest_api or "",
                "source_type": getattr(source, "source_type", "") or "",
                "query_config": getattr(source, "query_config", None) or {},
                "connection_overrides": getattr(source, "connection_overrides", None) or {},
                "connection_config": getattr(source, "connection_config", None) or {},
                "namespaces": _namespace_labels(source),
                "address": _stored_source_address(source),
            },
            bindable=True,
        )
        if brief:
            briefs.append(brief)
    return briefs


_MAX_WIDGETS = 12
_NUMBER_TYPES = {"number", "integer", "float", "int", "double"}
_TIME_TYPES = {"time", "datetime", "date", "timestamp"}
_METRIC_HINTS = ("percent", "usage", "count", "avg", "max", "min", "value", "cpu", "mem", "disk", "rate")
_LABEL_HINTS = ("name", "label", "title", "host", "display")
_RANK_HINTS = ("rank", "index", "order")
_PREFERRED_CHARTS = (
    "single",
    "gauge",
    "topN",
    "pie",
    "multiValue",
    "line",
    "bar",
    "table",
    "eventTable",
    "eventTimeline",
    "cardList",
    "nodeGraph",
    "radar",
    "topologyMap",
)
_REMOVE_RE = re.compile(r"删除|去掉|移除")
_REMOVE_NOISE = re.compile(r"去掉|删除|移除|不要了?|这个|那个|单值|组件|图表|卡片")
_PAGE_MARKERS = ("以下是用户当前正在查看的页面快照", "<current_page>", "## 仪表盘编辑状态")
_WIDGET_LINE_RE = re.compile(
    r"^- id=(?P<i>\S+)\s+name=(?P<name>.*?)\s+chart=(?P<chart>\S+)"
    r"(?:\s+nodeGraph=\S+)?"
    r"\s+dataSource=(?P<source>\S+)\s+fields=(?P<fields>.*?)\s+params=(?P<params>.*?)"
    r"\s+bindings=(?P<bindings>.*?)\s+pos=(?P<x>-?[\d.]+),(?P<y>-?[\d.]+),(?P<w>-?[\d.]+),(?P<h>-?[\d.]+)"
)
_ROLE_KEYS = {
    "selected": "selectedFields",
    "description": "descriptionField",
    "dimension": "dimensionField",
    "value": "valueField",
    "topNLabel": "topNLabelField",
    "topNValue": "topNValueField",
    "multiValueLabel": "multiValueLabelField",
    "multiValueValue": "multiValueValueField",
    "nodeSource": "nodeGraphSourceField",
    "nodeTarget": "nodeGraphTargetField",
    "nodeValue": "nodeGraphValueField",
    "nodePort": "nodeGraphTargetPortField",
    "timeline.time": "eventTimeline.timeField",
    "timeline.title": "eventTimeline.titleField",
    "timeline.description": "eventTimeline.descriptionField",
    "timeline.category": "eventTimeline.categoryField",
    "timeline.status": "eventTimeline.statusField",
    "timeline.link": "eventTimeline.linkField",
    "radar": None,
    "radarName": "radar.arrayNameField",
    "radarValue": "radar.arrayValueField",
    "cardTitle": "cardList.titleField",
    "cardDescription": "cardList.descriptionField",
    "cardLeading": "cardList.leading",
    "cardBadge": "cardList.badgeField",
    "cardTrailing": "cardList.trailingPrimaryField",
    "cardTrailing2": "cardList.trailingSecondaryField",
    "column": "tableConfig.columns",
}


def widget_specs() -> dict[str, dict]:
    return catalog_widget_specs()


def compact_text(text: str) -> str:
    return re.sub(r"[\s，。！？、,.!；;：:（）()]+", "", str(text or ""))


def user_utterance(message: str) -> str:
    text = str(message or "")
    for marker in _PAGE_MARKERS:
        index = text.find(marker)
        if index >= 0:
            text = text[:index]
    text = text.strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    return text


_DEFERRED_RE = re.compile(r"字段|筛选|单位|小数|阈值|精度|换算|值映射")
_UNSUPPORTED_RE = re.compile(r"分组|刷新周期|刷新间隔|另存|导出|网络拓扑|关联拓扑|场景组件|仪表盘改名|盘名")
_BUILD_RE = re.compile(r"搭盘|搭一个|搭建|搞一个|帮我.*仪表盘|加一张|加个|再加|新建.*仪表盘|创建.*仪表盘")
_DASHBOARD_CREATE_ACTION_RE = re.compile(r"搭建|创建|新建|新增|增加|生成|制作|配置|搞一个|做一个")
_DASHBOARD_NOUN_RE = re.compile(r"仪表盘|看板|大屏")
_EXTEND_ACTION_RE = re.compile(r"新增|增加|添加|加上|再加|补充")
_ADD_ONE_RE = re.compile(r"加一个")
_WIDGET_NOUN_RE = re.compile(r"图表|组件|卡片")
_IMPLICIT_WIDGET_GOAL_RE = re.compile(
    r"top\s*\d*|趋势|变化|走势|时间序列|分布|占比|比例|构成|明细|列表|清单|详情|" r"排行|排名|榜单|统计|计数|总数|数量|总量|概览|总览|概况|关系|依赖|拓扑",
    re.I,
)
_BUILD_NEGATION_RE = re.compile(r"(?:不想|不要|无需|别).{0,6}(?:搭建|创建|新建|新增|增加|生成|制作|配置)")
_SPLIT_RE = re.compile(r"加一张|加个|再加|搭一个|(?:新建|新增|增加|创建).*仪表盘")
_EDIT_RE = re.compile(r"改成|改为|换成|调成|调整|改名|标题|布局|每行|一行|宽度|高度|并排|挪到|移到|交换|删除|去掉|移除")
_CHART_ALIASES = (
    ("事件时间线", "eventTimeline"),
    ("时间线", "eventTimeline"),
    ("事件表格", "eventTable"),
    ("卡片列表", "cardList"),
    ("节点关系", "nodeGraph"),
    ("关系拓扑", "topologyMap"),
    ("柱状图", "bar"),
    ("柱状", "bar"),
    ("折线图", "line"),
    ("折线", "line"),
    ("饼图", "pie"),
    ("雷达图", "radar"),
    ("雷达", "radar"),
    ("多值", "multiValue"),
    ("单值", "single"),
    ("排行", "topN"),
    ("表格", "table"),
    ("卡片", "cardList"),
)


def _chart_type_from_text(text: str) -> str:
    folded = str(text or "")
    for label, chart_type in _CHART_ALIASES:
        if label.lower() in folded.lower():
            return chart_type
    return ""


def _creates_new_dashboard(utterance: str) -> bool:
    """「新增一个……仪表盘」是新建。盘名里的「概览」不算往当前盘追加组件。"""
    if not (_DASHBOARD_CREATE_ACTION_RE.search(utterance) and _DASHBOARD_NOUN_RE.search(utterance)):
        return False
    if _WIDGET_NOUN_RE.search(utterance):
        return False
    if re.search(r"(?:当前|这个|现有|已有).{0,12}(?:仪表盘|看板|大屏)|(?:仪表盘|看板|大屏)(?:上|里|中)", utterance):
        return False
    return True


_CATALOG_QUESTION_RE = re.compile(r"(?:有哪些|哪些|列出|罗列|都有什么|有什么|找一下|查一下).{0,40}数据源|" r"(?:能|可以|用于|用来).{0,24}数据源|" r"数据源(?:都)?有哪些(?!字段|参数|指标)")


def is_datasource_catalog_question(message: str) -> bool:
    """问有哪些数据源时只列目录。搭盘、改盘和问某个源的字段都不是目录咨询。"""
    utterance = user_utterance(message)
    if not utterance or classify_dashboard_request(utterance) != "none":
        return False
    if re.search(r"数据源的?(?:字段|参数|指标|返回)", utterance):
        return False
    return bool(_CATALOG_QUESTION_RE.search(utterance))


def classify_dashboard_request(message: str) -> str:
    """按用户这句话决定方案处理类型：revise、build、extend 或不支持的类型。"""
    utterance = user_utterance(message)
    compact = compact_text(utterance)
    if not compact:
        return "none"
    if _creates_new_dashboard(utterance):
        return "build"
    implicit_widget = _WIDGET_NOUN_RE.search(utterance) or _IMPLICIT_WIDGET_GOAL_RE.search(utterance)
    chart_request = bool(_chart_type_from_text(utterance))
    if (_EXTEND_ACTION_RE.search(utterance) or _ADD_ONE_RE.search(utterance)) and (implicit_widget or chart_request):
        return "extend"
    editing = bool(_EDIT_RE.search(compact) or _REMOVE_RE.search(compact))
    if _REMOVE_RE.search(compact) and _SPLIT_RE.search(utterance):
        return "split"
    if editing and _DEFERRED_RE.search(compact) and not _REMOVE_RE.search(compact):
        return "deferred"
    if editing and _UNSUPPORTED_RE.search(compact):
        return "unsupported"
    if editing:
        return "revise"
    semantic_build = _DASHBOARD_CREATE_ACTION_RE.search(utterance) and _DASHBOARD_NOUN_RE.search(utterance)
    if _BUILD_RE.search(utterance) or (semantic_build and not _BUILD_NEGATION_RE.search(utterance)):
        return "build"
    return "none"


def preserve_placed_widgets(layout: list[dict]) -> list[dict]:
    """有坐标的按栅格收一下。没写坐标的保持不写，避免改字段时把已有组件挪到默认宽高。"""
    from apps.operation_analysis.services.dashboard_widget_draft import fit_layout_to_grid

    columns = _proposal_grid_columns()
    placed = []
    omitted = []
    for item in layout:
        if isinstance(item, dict) and item.get("x") is not None and item.get("y") is not None:
            placed.append(item)
        else:
            omitted.append(item)
    return fit_layout_to_grid(placed, columns) + omitted
