"""WikiLink enrichment for immutable candidate-generation page versions."""

from django.db import transaction
from django.db.models import Max

from apps.opspilot.models import KnowledgePage, PageVersion, WikiGeneration, WikiGenerationPage, WikiKnowledgeBase
from apps.opspilot.services.wiki.generation_service import put_generation_member
from apps.opspilot.services.wiki.wikilink_enrichment_service import WikilinkResult, allowed_title_map, enrich_wikilink_body

_TRACE_ACTIONS = frozenset({"create", "restore", "update", "unchanged"})


class GenerationWikilinkEnrichmentError(Exception):
    def __init__(self, code, message, *, details=None):
        self.code = str(code)
        self.details = dict(details or {})
        super().__init__(message)


def _member_title(member):
    return ((member.page_display_snapshot or {}).get("title") or member.page.title or "").strip()


def _candidate_members(candidate_id, page_ids):
    candidate = WikiGeneration.objects.filter(pk=candidate_id).first()
    if candidate is None:
        raise GenerationWikilinkEnrichmentError(
            "generation_not_found",
            "generation 不存在",
            details={"generation_id": candidate_id},
        )
    if candidate.status != "preparing":
        raise GenerationWikilinkEnrichmentError(
            "generation_status_conflict",
            "只有 preparing generation 可以补充 WikiLink",
            details={"generation_id": candidate.pk, "status": candidate.status},
        )

    members = list(candidate.page_members.select_related("page", "page_version").order_by("page_id"))
    requested_ids = {int(page_id) for page_id in page_ids if page_id}
    member_ids = {member.page_id for member in members}
    missing_ids = sorted(requested_ids - member_ids)
    if missing_ids:
        raise GenerationWikilinkEnrichmentError(
            "generation_member_missing",
            "待补链页面不属于 candidate generation",
            details={"generation_id": candidate.pk, "page_ids": missing_ids},
        )
    return candidate, members, requested_ids


@transaction.atomic
def _replace_candidate_member_version(
    candidate_id,
    *,
    page_id,
    source_page_version_id,
    body,
    build_record,
    operator,
    method,
    inserted_count,
):
    identity = WikiGeneration.objects.filter(pk=candidate_id).values("knowledge_base_id").first()
    if identity is None:
        raise GenerationWikilinkEnrichmentError(
            "generation_not_found",
            "generation 不存在",
            details={"generation_id": candidate_id},
        )
    knowledge_base = WikiKnowledgeBase.objects.select_for_update().get(pk=identity["knowledge_base_id"])
    candidate = WikiGeneration.objects.select_for_update().get(
        pk=candidate_id,
        knowledge_base=knowledge_base,
    )
    if candidate.status != "preparing":
        raise GenerationWikilinkEnrichmentError(
            "generation_status_conflict",
            "只有 preparing generation 可以补充 WikiLink",
            details={"generation_id": candidate.pk, "status": candidate.status},
        )
    page = KnowledgePage.objects.select_for_update().get(
        pk=page_id,
        knowledge_base=knowledge_base,
    )
    member = WikiGenerationPage.objects.select_for_update().select_related("page_version", "directory").get(generation=candidate, page=page)
    if member.page_version_id != source_page_version_id:
        raise GenerationWikilinkEnrichmentError(
            "generation_member_version_changed",
            "candidate 页面版本已变化",
            details={
                "generation_id": candidate.pk,
                "page_id": page.pk,
                "expected_page_version_id": source_page_version_id,
                "actual_page_version_id": member.page_version_id,
            },
        )
    source_version = member.page_version
    if source_version.created_in_generation_id != candidate.pk:
        raise GenerationWikilinkEnrichmentError(
            "generation_page_version_not_owned",
            "只能补充 candidate generation 自己创建的页面版本",
            details={
                "generation_id": candidate.pk,
                "page_id": page.pk,
                "page_version_id": source_version.pk,
            },
        )

    version = PageVersion.objects.create(
        page=page,
        no=(page.page_versions.aggregate(value=Max("no"))["value"] or 0) + 1,
        body=body,
        meta_snapshot={
            **(source_version.meta_snapshot or {}),
            "candidate_generation_id": candidate.pk,
            "wikilink_enrichment": {
                "source_page_version_id": source_version.pk,
                "method": method,
                "inserted_count": inserted_count,
            },
        },
        change_type="wikilink_enrich",
        build_record=build_record,
        created_in_generation=candidate,
        is_current=False,
        created_by=operator or "",
    )
    put_generation_member(
        candidate.pk,
        page_id=page.pk,
        page_version_id=version.pk,
        directory_id=member.directory_id,
        assignment_mode=member.assignment_mode,
        page_status=member.page_status,
        display_snapshot=member.page_display_snapshot,
    )
    return version.pk


def _trace_result(member, outcome, result_page_version_id=None):
    result = {
        "page_id": member.page_id,
        "status": outcome.status,
        "method": outcome.method,
        "inserted_count": outcome.inserted_count,
        "source_page_version_id": member.page_version_id,
        "result_page_version_id": result_page_version_id or member.page_version_id,
    }
    if outcome.reason:
        result["reason"] = outcome.reason[:64]
    if outcome.error_type:
        result["error_type"] = outcome.error_type[:64]
    return result


def enrich_generation_pages_wikilinks(
    candidate_id,
    page_ids,
    llm_model_id,
    invoke_llm,
    *,
    build_record,
    operator="",
    canonicalize=None,
    alias_terms_resolver=None,
):
    """Enrich candidate-owned versions without touching the active snapshot."""

    candidate, members, requested_ids = _candidate_members(candidate_id, page_ids)
    if not requested_ids:
        return []

    results = []
    titles = None
    for member in members:
        if member.page_id not in requested_ids:
            continue
        if member.page_version.created_in_generation_id != candidate.pk:
            results.append(_trace_result(member, WikilinkResult("skipped", reason="reused_page_version")))
            continue
        if titles is None:
            titles = {target.page_id: _member_title(target) for target in members}
        allowed = allowed_title_map(titles, member.page_id, canonicalize, alias_terms_resolver)
        outcome = enrich_wikilink_body(
            member.page_id,
            titles[member.page_id],
            member.page_version.body or "",
            allowed,
            llm_model_id,
            invoke_llm,
            generation_id=candidate.pk,
        )
        version_id = None
        if outcome.status == "changed":
            version_id = _replace_candidate_member_version(
                candidate.pk,
                page_id=member.page_id,
                source_page_version_id=member.page_version_id,
                body=outcome.body,
                build_record=build_record,
                operator=operator,
                method=outcome.method,
                inserted_count=outcome.inserted_count,
            )
        results.append(_trace_result(member, outcome, version_id))
    return results


def apply_generation_wikilink_trace(page_actions, enrichment_results):
    """Attach bounded enrichment facts and the final published version id."""

    by_page_id = {item["page_id"]: item for item in enrichment_results or []}
    for action in page_actions or []:
        result = by_page_id.get(action.get("page_id"))
        if result is None or action.get("action") not in _TRACE_ACTIONS:
            continue
        action["page_version_id"] = result["result_page_version_id"]
        action["wikilink_enrichment"] = {key: value for key, value in result.items() if key not in {"page_id", "result_page_version_id"}}
    return page_actions


__all__ = [
    "GenerationWikilinkEnrichmentError",
    "apply_generation_wikilink_trace",
    "enrich_generation_pages_wikilinks",
]
