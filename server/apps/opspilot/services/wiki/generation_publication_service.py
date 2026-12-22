"""Wiki 候选代次发布前的链接与别名处理，以及构建记录的终态写入。"""

from functools import cache
from itertools import chain

from apps.opspilot.services.wiki.build_service import generation_publish_status, generation_skip_checkpoint
from apps.opspilot.services.wiki.colloquial_alias_service import enrich_generation_colloquial_aliases_safely
from apps.opspilot.services.wiki.generation_wikilink_enrichment_service import apply_generation_wikilink_trace, enrich_generation_pages_wikilinks
from apps.opspilot.services.wiki.title_service import canonical_title, title_alias_terms_for_enrichment
from apps.opspilot.services.wiki.wiki_budget_service import new_alias_enrich_call_budget


def enrich_staged_pages(knowledge_base, context, build, *, page_ids, page_actions, source_trace, operator, llm_model_id, invoke_llm, budget=None):
    # 同一次发布的候选页面共享标题规则，缓存仅存活于本次调用。
    results = enrich_generation_pages_wikilinks(
        context.candidate_generation_id,
        page_ids,
        None,
        invoke_llm,
        build_record=build,
        operator=operator,
        canonicalize=cache(lambda value: canonical_title(knowledge_base, value)),
        alias_terms_resolver=cache(lambda value: title_alias_terms_for_enrichment(knowledge_base, value)),
    )
    # 全量重建按资料记录来源，单资料构建和更新直接记录在根上。一次建索引回写全部轨迹。
    traces = source_trace.get("materials", (source_trace,))
    material_actions = chain.from_iterable(trace["page_actions"] for trace in traces)
    apply_generation_wikilink_trace(chain(page_actions, material_actions), results)

    # 单资料沿用原有调用预算，全量重建单独分配别名预算。
    source_trace["colloquial_aliases"] = enrich_generation_colloquial_aliases_safely(
        context.candidate_generation_id,
        page_ids,
        llm_model_id=llm_model_id,
        invoke_llm=invoke_llm,
        budget=budget if budget is not None else new_alias_enrich_call_budget(),
        llm_when="if_empty",
    )


def material_overview_hook(source_trace, *, llm_model_id, budget, invoke_llm):
    """构建和更新都在激活前生成概览，沿用本资料的预算和来源轨迹。"""

    def enhance(candidate):
        from apps.opspilot.services.wiki.generation_navigation_service import enhance_generation_overviews

        source_trace["semantic_overview"] = enhance_generation_overviews(
            candidate.pk, llm_model_id=llm_model_id, budget=budget, invoke_llm=invoke_llm
        )

    return enhance


def save_published_build(locked_build, *, counts, affected_page_ids, skipped, budget_trace):
    """调用方已在发布事务中锁定记录并填写 inputs 和 maintenance。"""
    locked_build.counts = counts
    locked_build.affected_pages = list(dict.fromkeys(affected_page_ids))
    locked_build.errors = list(skipped or ())
    locked_build.budget_trace = budget_trace
    # 资料更新没有 map 跳过记录，保留原检查点。构建和重建即使无跳过项也要清空旧检查点。
    if skipped is not None:
        locked_build.checkpoint = generation_skip_checkpoint(skipped)
    locked_build.stage = "done"
    locked_build.status = generation_publish_status(skipped)
    locked_build.progress = 100
    locked_build.save(
        update_fields=[
            "inputs",
            "counts",
            "affected_pages",
            "maintenance",
            "errors",
            "budget_trace",
            *(["checkpoint"] if skipped is not None else []),
            "stage",
            "status",
            "progress",
            "updated_at",
        ]
    )
