"""One bounded Overview call for low-confidence generation-index queries."""

from __future__ import annotations

import json
from dataclasses import dataclass

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.common.internal_output import strict_format
from apps.opspilot.models import WikiGenerationOverview
from apps.opspilot.services.wiki.wiki_budget_service import estimate_tokens


@dataclass(frozen=True)
class OverviewRouteResult:
    scopes: tuple
    knowledge_tokens: int
    llm_called: bool
    status: str


def _parse_scopes(raw, allowed):
    text = str(raw or "").strip()
    try:
        payload = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    codes = payload.get("scopes") if isinstance(payload, dict) else None
    if not isinstance(codes, list) or any(not isinstance(code, str) or code not in allowed for code in codes):
        return None
    return tuple(dict.fromkeys(allowed[code] for code in codes))[:3]


def route_overview_scopes(
    scopes,
    query,
    *,
    llm_model_id,
    call_budget,
    knowledge_token_limit,
    invoke_llm,
):
    """Select at most three directory scopes with one shared Overview call."""

    if not llm_model_id or call_budget.remaining_calls <= 1:
        return OverviewRouteResult((), 0, False, "skipped")
    catalog_limit = max(0, min(int(knowledge_token_limit) // 3, 2000))
    if catalog_limit <= 0:
        return OverviewRouteResult((), 0, False, "budget_unavailable")

    allowed = {}
    catalog = []
    used_tokens = 0
    for knowledge_base, read_scope in scopes:
        if read_scope.generation_id is None:
            continue
        overviews = (
            WikiGenerationOverview.objects.filter(
                generation_id=read_scope.generation_id,
                directory_id__isnull=False,
            )
            .select_related("directory")
            .order_by("directory__sort_order", "directory_id")
        )
        for overview in overviews:
            text = overview.semantic_text if overview.semantic_status == "ready" and overview.semantic_text else overview.deterministic_text
            row = {
                "code": f"s{len(catalog)}",
                "directory": overview.directory.name,
                "overview": str(text or "")[:800],
            }
            row_tokens = estimate_tokens(json.dumps(row, ensure_ascii=False))
            if used_tokens + row_tokens > catalog_limit:
                continue
            catalog.append(row)
            allowed[row["code"]] = (knowledge_base.pk, overview.directory_id)
            used_tokens += row_tokens
    if not catalog:
        return OverviewRouteResult((), 0, False, "catalog_empty")

    system = "根据 query，从 catalog 选择最可能包含答案的目录，最多 3 个。仅返回目录的 code。" '只输出 JSON 对象，例如 {"scopes":["s0"]}。没有可靠目录时返回 {"scopes":[]}。'
    prompt = json.dumps({"query": query, "catalog": catalog}, ensure_ascii=False)
    response_format = strict_format(
        "wiki_overview_route",
        {"scopes": {"type": "array", "items": {"type": "string", "enum": list(allowed)}}},
    )
    # 查询路由是可选增强：LLM 截断/空输出不得打断主对话，降级为未选目录继续检索。
    try:
        raw = invoke_llm(
            llm_model_id,
            prompt,
            budget=call_budget,
            stage="query_overview_route",
            system=system,
            response_format=response_format,
            output_reserve=800,
        )
    except Exception as exc:
        logger.warning(
            "Wiki overview route LLM 失败，降级为未选目录: %s",
            exc,
        )
        return OverviewRouteResult((), used_tokens, True, "llm_failed")
    selected = _parse_scopes(raw, allowed)
    if selected is None:
        return OverviewRouteResult((), used_tokens, True, "invalid_output")
    return OverviewRouteResult(
        selected,
        used_tokens,
        True,
        "routed" if selected else "no_scope",
    )


__all__ = ["OverviewRouteResult", "route_overview_scopes"]
