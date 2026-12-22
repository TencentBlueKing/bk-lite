"""Generation-scoped deterministic Wiki relation materialization."""

from collections import defaultdict
from itertools import chain

from django.db import transaction

from apps.opspilot.models import PageEvidence, PageRelation, WikiGeneration, WikiKnowledgeBase
from apps.opspilot.services.wiki.relation_service import LINK_RE, shared_page_pairs
from apps.opspilot.services.wiki.title_service import TitleResolver


class GenerationRelationError(Exception):
    def __init__(self, code, message, *, details=None):
        self.code = str(code)
        self.details = dict(details or {})
        super().__init__(message)


def _link_key(titles, value):
    normalized = titles.canonical(value) or (value or "").strip()
    return "".join(char for char in normalized.casefold() if not char.isspace() and char not in "-_\\/")


def _shared_sources(candidate, page_ids, pending_material_ids_by_page, replace_material_ids_for_pages):
    pending = {
        int(page_id): {int(material_id) for material_id in material_ids if material_id}
        for page_id, material_ids in (pending_material_ids_by_page or {}).items()
    }
    replace_pages = {int(page_id) for page_id in (replace_material_ids_for_pages or ())}
    existing = PageEvidence.objects.filter(page_id__in=page_ids - replace_pages).values_list("page_id", "material_id")
    added = ((page_id, material_id) for page_id in page_ids for material_id in pending.get(page_id, ()))

    shared = {}
    for pair, material_id in shared_page_pairs(chain(existing, added)):
        count, first = shared.get(pair, (0, material_id))
        shared[pair] = (count + 1, min(first, material_id))
    return [
        PageRelation(
            generation=candidate,
            from_page_id=left,
            to_page_id=right,
            relation_type="shared_source",
            weight=float(count),
            via_material_id=first,
        )
        for (left, right), (count, first) in sorted(shared.items())
    ]


@transaction.atomic
def rebuild_generation_relations(
    candidate_id,
    *,
    pending_material_ids_by_page=None,
    replace_material_ids_for_pages=None,
):
    """Replace relations of one preparing candidate without touching active data."""

    identity = WikiGeneration.objects.filter(pk=candidate_id).values("id", "knowledge_base_id").first()
    if identity is None:
        raise GenerationRelationError(
            "generation_not_found",
            "generation 不存在",
            details={"generation_id": candidate_id},
        )
    knowledge_base = WikiKnowledgeBase.objects.select_for_update().get(pk=identity["knowledge_base_id"])
    candidate = WikiGeneration.objects.select_for_update().get(pk=candidate_id, knowledge_base=knowledge_base)
    if candidate.status != "preparing":
        raise GenerationRelationError(
            "generation_status_conflict",
            "只有 preparing generation 可以重建关系",
            details={"generation_id": candidate.pk, "status": candidate.status},
        )

    titles = TitleResolver(knowledge_base)
    bodies = {}
    by_exact = defaultdict(list)
    by_key = defaultdict(list)
    for member in candidate.page_members.select_related("page", "page_version").order_by("page_id"):
        display = member.page_display_snapshot or {}
        title = (display.get("title") or member.page.title or "").strip()
        bodies[member.page_id] = member.page_version.body or ""
        by_exact[title].append(member.page_id)
        by_key[_link_key(titles, title)].append(member.page_id)

    relations = _shared_sources(candidate, bodies.keys(), pending_material_ids_by_page, replace_material_ids_for_pages)
    issues = []
    for source_id, body in bodies.items():
        seen_targets = set()
        for match in LINK_RE.finditer(body):
            title = match.group(1).strip()
            matches = by_exact.get(title) or by_key.get(_link_key(titles, title), ())
            candidates = [target for target in matches if target != source_id]
            if len(candidates) != 1:
                issues.append(
                    {
                        "code": "ambiguous_link" if candidates else "broken_relation",
                        "from_page_id": source_id,
                        "target": title,
                        "candidate_page_ids": candidates,
                    }
                )
                continue
            target_id = candidates[0]
            if target_id not in seen_targets:
                seen_targets.add(target_id)
                relations.append(
                    PageRelation(generation=candidate, from_page_id=source_id, to_page_id=target_id, relation_type="reference", weight=1.0)
                )

    candidate.relations.all().delete()
    PageRelation.objects.bulk_create(relations, batch_size=500)
    return {
        "generation_id": candidate.pk,
        "relation_count": len(relations),
        "issues": issues,
    }


__all__ = ["GenerationRelationError", "rebuild_generation_relations"]
