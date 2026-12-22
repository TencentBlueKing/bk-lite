import pytest

from apps.opspilot.models import WikiGeneration
from apps.opspilot.services.wiki.generation_service import activate_generation, begin_generation, clone_base_snapshot, mark_generation_ready
from apps.opspilot.services.wiki.page_service import create_manual_page
from apps.opspilot.services.wiki.structure_service import bootstrap_knowledge_base

pytestmark = pytest.mark.django_db(transaction=True)


def _ready_kb_with_page(wiki_factory):
    knowledge_base = wiki_factory.knowledge_base()
    bootstrap_knowledge_base(knowledge_base, operator="admin")
    page = create_manual_page(
        knowledge_base,
        page_type="concept",
        title="发布一致性",
        body="正文 v1",
        created_by="admin",
    )
    knowledge_base.refresh_from_db()
    return knowledge_base, page


def _candidate(knowledge_base, suffix):
    candidate = begin_generation(
        knowledge_base=knowledge_base,
        kind="governance",
        base_generation_id=knowledge_base.active_generation_id,
        structure_revision_id=knowledge_base.active_structure_revision_id,
        pipeline_version=f"test-{suffix}",
        source_fingerprints=[],
        operator="admin",
    )
    clone_base_snapshot(candidate.id)
    mark_generation_ready(candidate.id)
    candidate.refresh_from_db()
    return candidate


def test_manual_page_creation_publishes_complete_new_generation(wiki_factory):
    knowledge_base = wiki_factory.knowledge_base()
    bootstrap_knowledge_base(knowledge_base, operator="admin")
    knowledge_base.refresh_from_db()
    baseline_id = knowledge_base.active_generation_id

    page = create_manual_page(
        knowledge_base,
        page_type="concept",
        title="人工知识",
        body="内容",
        created_by="admin",
    )

    knowledge_base.refresh_from_db()
    page.refresh_from_db()
    active = knowledge_base.active_generation
    member = active.page_members.get(page=page)
    assert active.id != baseline_id
    assert active.status == "active"
    assert WikiGeneration.objects.get(pk=baseline_id).status == "superseded"
    assert member.page_version_id == page.current_version_id
    assert member.directory_id == page.directory_id
    assert member.assignment_mode == "manual"
    assert member.page_status == "active"


def test_two_candidates_from_same_base_only_first_can_activate(wiki_factory):
    knowledge_base, page = _ready_kb_with_page(wiki_factory)
    base_generation_id = knowledge_base.active_generation_id
    structure_revision = knowledge_base.active_structure_revision
    first = _candidate(knowledge_base, "first")
    second = _candidate(knowledge_base, "second")

    first_result = activate_generation(
        first.id,
        requested_base_generation_id=base_generation_id,
        expected_structure_revision_id=structure_revision.id,
        expected_structure_version=structure_revision.revision_no,
    )
    second_result = activate_generation(
        second.id,
        requested_base_generation_id=base_generation_id,
        expected_structure_revision_id=structure_revision.id,
        expected_structure_version=structure_revision.revision_no,
    )

    knowledge_base.refresh_from_db()
    first.refresh_from_db()
    second.refresh_from_db()
    assert first_result.outcome == "active"
    assert second_result.outcome == "superseded"
    assert knowledge_base.active_generation_id == first.id
    assert first.status == "active"
    assert second.status == "superseded"
    assert first.page_members.get(page=page).page_version_id == page.current_version_id


def test_candidate_clone_does_not_mutate_active_snapshot_before_activation(wiki_factory):
    knowledge_base, page = _ready_kb_with_page(wiki_factory)
    active_id = knowledge_base.active_generation_id

    candidate = _candidate(knowledge_base, "isolated")

    knowledge_base.refresh_from_db()
    assert knowledge_base.active_generation_id == active_id
    assert WikiGeneration.objects.get(pk=active_id).status == "active"
    assert candidate.status == "ready"
    assert candidate.page_members.get(page=page).page_version_id == page.current_version_id


@pytest.mark.parametrize("rollback", [False, True])
def test_copying_snapshot_twice_respects_candidate_edits_only_for_incremental_clones(wiki_factory, rollback):
    from apps.opspilot.models import PageRelation
    from apps.opspilot.services.wiki.generation_service import clone_rollback_snapshot

    kb, first = _ready_kb_with_page(wiki_factory)
    second = create_manual_page(kb, "concept", "另一个页面", body="正文")
    kb.refresh_from_db()
    source = kb.active_generation
    PageRelation.objects.create(generation=source, from_page=first, to_page=second, relation_type="reference", weight=2.5)
    candidate = begin_generation(
        knowledge_base=kb,
        kind="rollback" if rollback else "governance",
        base_generation_id=source.pk,
        rollback_of_id=source.pk if rollback else None,
        structure_revision_id=kb.active_structure_revision_id,
        pipeline_version="test-copy",
    )
    clone = clone_rollback_snapshot if rollback else clone_base_snapshot
    assert clone(candidate.pk, batch_size=1) == {"members": 2, "relations": 1}
    candidate.page_members.filter(page=first).update(page_display_snapshot={"title": "临时编辑"})
    candidate.relations.update(weight=4.5)
    assert clone(candidate.pk, batch_size=1) == {"members": 2, "relations": 1}

    source_member = source.page_members.get(page=first)
    assert source_member.page_display_snapshot["title"] == first.title
    assert source.relations.get().weight == 2.5
    assert candidate.page_members.get(page=first).page_display_snapshot["title"] == (first.title if rollback else "临时编辑")
    assert candidate.relations.get().weight == (2.5 if rollback else 4.5)


def test_candidate_relations_combine_pending_sources_without_changing_active_graph(wiki_factory):
    from apps.opspilot.models import PageEvidence
    from apps.opspilot.services.wiki.generation_relation_service import rebuild_generation_relations

    kb = wiki_factory.bootstrapped_knowledge_base()
    target = wiki_factory.page(knowledge_base=kb, title="target")
    source = wiki_factory.page(knowledge_base=kb, title="source", body="[[target]] [[target]] [[lost]]")
    kb.refresh_from_db()
    first, second, removed = [wiki_factory.material(knowledge_base=kb) for _ in range(3)]
    for page in [source, target]:
        PageEvidence.objects.create(page=page, material=removed)
    PageEvidence.objects.create(page=target, material=second)
    active_edges = list(kb.active_generation.relations.values_list("pk", flat=True))
    candidate = begin_generation(
        knowledge_base=kb,
        kind="governance",
        base_generation_id=kb.active_generation_id,
        structure_revision_id=kb.active_structure_revision_id,
        pipeline_version="test-relations",
    )
    clone_base_snapshot(candidate.pk)
    result = rebuild_generation_relations(
        candidate.pk,
        pending_material_ids_by_page={source.id: [second.id, first.id], target.id: [first.id, second.id, second.id]},
        replace_material_ids_for_pages=[source.id],
    )
    assert result["issues"] == [{"code": "broken_relation", "from_page_id": source.id, "target": "lost", "candidate_page_ids": []}]
    assert list(candidate.relations.order_by("id").values_list("from_page_id", "to_page_id", "relation_type", "weight", "via_material_id")) == [
        (target.id, source.id, "shared_source", 2.0, first.id),
        (source.id, target.id, "reference", 1.0, None),
    ]
    assert list(kb.active_generation.relations.values_list("pk", flat=True)) == active_edges
