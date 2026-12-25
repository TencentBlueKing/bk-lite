from types import SimpleNamespace

import pytest

from apps.opspilot.services.wiki import build_generation_service as staging
from apps.opspilot.services.wiki import candidate_adapter_contract, decision_service, directory_assignment_service


@pytest.mark.parametrize(
    ("score", "fallback", "expected", "low"),
    [(None, 0.9, 0.9, False), (0, 0.9, 0.0, True), ("bad", 0.2, None, False), (2, None, 1.0, False), (0.6, None, 0.6, False)],
)
def test_generated_confidence_keeps_explicit_zero_and_defaults_invalid_threshold(mocker, score, fallback, expected, low):
    route = mocker.patch.object(directory_assignment_service, "resolve_page_directory")
    directory_assignment_service.resolve_generated_page_directory(
        SimpleNamespace(generation_rules={"directory_confidence_threshold": "invalid"}),
        1,
        {"confidence": fallback, "directory_confidence": score},
        assignment_mode="auto",
        current_directory=None,
        classification_root_id=None,
    )
    assert route.call_args.kwargs["confidence"] == expected
    assert route.call_args.kwargs["low_confidence"] is low


@pytest.mark.parametrize(("rebuild", "frozen_id", "expected"), [(False, 5, 5), (True, 5, 5), (True, None, 7)])
def test_body_candidate_uses_base_snapshot_before_live_page(mocker, rebuild, frozen_id, expected):
    incoming = {"material_id": 3, "material_version_id": 4, "content_hash": "a"}
    mocker.patch.object(staging, "material_fingerprint", return_value=incoming)
    mocker.patch.object(decision_service, "build_participants_from_page_evidence", return_value=[{"material_id": 3, "content_hash": "a"}])
    create = mocker.patch.object(candidate_adapter_contract.DjangoKnowledgeCandidateAdapter, "create_body_conflict")
    page = SimpleNamespace(pk=1, knowledge_base_id=2, current_version_id=7)
    member = SimpleNamespace(page_version_id=frozen_id) if frozen_id else None
    context = SimpleNamespace(structure_fingerprint="fingerprint", candidate_generation_id=12)
    staging.stage_body_candidate(page, member, object(), SimpleNamespace(pk=8), context, "draft", "user", full_rebuild=rebuild)

    assert create.call_args.kwargs["incoming"] == incoming
    assert create.call_args.kwargs["conflict_key"].locked_current_version_id == expected
    assert create.call_args.kwargs["generation_id"] == 12
    assert page.current_version_id == 7


@pytest.mark.django_db
def test_material_update_keeps_progress_checkpoint_and_records_committed_action(wiki_factory):
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.services.wiki.rebuild_service import rebuild_knowledge_base
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = wiki_factory.bootstrapped_knowledge_base()
    material = wiki_factory.ready_material(knowledge_base=kb)
    # 创建真实的 AI 代次快照，手工页面的贡献者会冻结为 human。
    initial = rebuild_knowledge_base(kb, generator=lambda _material: [{"title": "告警规则", "body": "原规则", "page_type": "concept"}])
    (page_id,) = initial.affected_pages

    def generate(_page, _material):
        BuildRecord.objects.filter(knowledge_base=kb, trigger="material_update", status="running").update(checkpoint={"cursor": 3})
        return "修订后的规则"

    record = propose_update(material, generator=generate)
    record.refresh_from_db()
    assert record.status == "success"
    assert record.checkpoint == {"cursor": 3}
    assert record.affected_pages == [page_id]
    assert record.counts["updated"] == 1
    (action,) = record.inputs["source_trace"]["page_actions"]
    assert action["action"] == "update"
    assert action["page_id"] == page_id
    assert action["material_id"] == material.pk
    assert "locator" not in action


@pytest.mark.django_db
def test_material_update_routes_ai_unchanged_and_human_conflict(wiki_factory):
    from apps.opspilot.models import CheckItem, MaterialVersion, PageEvidence
    from apps.opspilot.services.wiki.page_service import create_manual_page
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = wiki_factory.bootstrapped_knowledge_base()
    material = wiki_factory.ready_material(knowledge_base=kb)
    old_material_version = MaterialVersion.objects.create(material=material, content_hash="b" * 64)
    ai_page = create_manual_page(kb, "concept", "AI page", body="AI old", contribution="ai")
    unchanged_page = create_manual_page(kb, "concept", "Human same", body="Keep", contribution="human")
    conflict_page = create_manual_page(kb, "concept", "Human conflict", body="Original", contribution="human")
    for page in (ai_page, unchanged_page, conflict_page):
        PageEvidence.objects.create(page=page, material=material, material_version=old_material_version)

    bodies = {ai_page.pk: "AI new", unchanged_page.pk: "Keep", conflict_page.pk: "Proposed"}
    record = propose_update(material, generator=lambda page, _material: bodies[page.pk])

    assert record.status == "success"
    assert record.counts == {"new": 0, "updated": 1, "unchanged": 1, "pending_review": 1}
    assert record.affected_pages == [ai_page.pk, unchanged_page.pk, conflict_page.pk]
    ai_page.refresh_from_db()
    unchanged_page.refresh_from_db()
    conflict_page.refresh_from_db()
    assert ai_page.current_version.body == "AI new"
    assert unchanged_page.current_version.body == "Keep"
    assert conflict_page.current_version.body == "Original"
    for page in (ai_page, unchanged_page):
        assert PageEvidence.objects.filter(page=page, material=material, material_version=material.current_version).count() == 1
    assert PageEvidence.objects.filter(page=conflict_page, material=material, material_version=material.current_version).count() == 0
    assert PageEvidence.objects.filter(page=conflict_page, material=material, material_version=old_material_version).count() == 1
    check = CheckItem.objects.get(pk=record.inputs["source_trace"]["page_actions"][2]["check_id"])
    assert check.check_type == "cannot_merge"
    assert check.status == "open"
    assert check.candidate_version.body == "Proposed"
    assert [item["action"] for item in record.inputs["source_trace"]["page_actions"]] == ["update", "unchanged", "candidate"]


@pytest.mark.django_db
def test_rebuild_links_new_pages_sharing_evidence_before_activation(wiki_factory):
    from apps.opspilot.models import PageEvidence
    from apps.opspilot.services.wiki.rebuild_service import rebuild_knowledge_base

    kb = wiki_factory.bootstrapped_knowledge_base()
    material = wiki_factory.ready_material(knowledge_base=kb)
    pages = [
        {"title": "告警规则", "body": "检测阈值", "page_type": "concept"},
        {"title": "告警通知", "body": "通知方式", "page_type": "concept"},
    ]
    result = rebuild_knowledge_base(kb, generator=lambda _material: pages)

    kb.refresh_from_db()
    assert result.status == "success"
    assert len(result.affected_pages) == 2
    link = kb.active_generation.relations.get(relation_type="shared_source")
    assert {link.from_page_id, link.to_page_id} == set(result.affected_pages)
    assert (link.via_material_id, link.weight) == (material.pk, 1.0)
    evidence = PageEvidence.objects.filter(material=material, material_version=material.current_version)
    assert set(evidence.values_list("page_id", flat=True)) == set(result.affected_pages)


@pytest.mark.django_db
@pytest.mark.parametrize("selected", [0, 1])
def test_rebuild_keeps_each_conflict_card_bound_to_its_material(wiki_factory, selected):
    from apps.opspilot.models import CheckItem
    from apps.opspilot.serializers.wiki_serializers import CheckItemSerializer
    from apps.opspilot.services.wiki.active_generation_query_service import page_queryset, page_snapshot
    from apps.opspilot.services.wiki.check_service import decide_check
    from apps.opspilot.services.wiki.page_service import create_manual_page
    from apps.opspilot.services.wiki.rebuild_service import rebuild_knowledge_base

    kb = wiki_factory.bootstrapped_knowledge_base()
    page = create_manual_page(kb, "concept", "告警阈值", body="原值")
    materials = [
        wiki_factory.ready_material(knowledge_base=kb, name="阈值 60", content_hash="a" * 64),
        wiki_factory.ready_material(knowledge_base=kb, name="阈值 80", content_hash="b" * 64),
    ]

    def generate(material):
        return [{"title": page.title, "page_type": "concept", "body": material.name}]

    build = rebuild_knowledge_base(kb, generator=generate)
    checks = list(CheckItem.objects.filter(knowledge_base=kb, status="open").order_by("id"))
    assert len(checks) == build.counts["pending_review"] == 2
    cards = [CheckItemSerializer(check).data["new_knowledge"] for check in checks]
    assert [(card["body"], card["material_id"], card["material_version_id"]) for card in cards] == [
        (material.name, material.pk, material.current_version_id) for material in materials
    ]
    assert page_snapshot(page_queryset(kb).get(pk=page.pk)).body == "原值"

    rebuild_knowledge_base(kb, generator=generate)
    assert list(CheckItem.objects.filter(knowledge_base=kb, status="open").order_by("id")) == checks
    chosen = materials[selected]
    assert decide_check(checks[selected], "use_new", material=chosen, operator="reviewer")
    assert page_snapshot(page_queryset(kb).get(pk=page.pk)).body == chosen.name
    assert page.evidences.get().material_version_id == chosen.current_version_id
    stale = checks[1 - selected]
    decide_check(stale, "use_new", material=materials[1 - selected], operator="reviewer")
    stale.refresh_from_db()
    assert stale.status == "auto_resolved"
    assert page_snapshot(page_queryset(kb).get(pk=page.pk)).body == chosen.name


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("rollback", [False, True])
def test_material_deletion_clears_only_invalidated_vectors_atomically(wiki_factory, mocker, rollback):
    from django.db import transaction

    from apps.opspilot.models import Material, PageChunk, PageEvidence
    from apps.opspilot.services.wiki.page_service import create_manual_page
    from apps.opspilot.services.wiki.update_service import handle_material_deletion

    kb = wiki_factory.bootstrapped_knowledge_base()
    primary = wiki_factory.ready_material(knowledge_base=kb, name="first")
    other = wiki_factory.ready_material(knowledge_base=kb, name="second")
    pages = []
    for title, sources in [("sole", [primary]), ("shared", [primary, other])]:
        page = create_manual_page(kb, "concept", title, body="original")
        for source in sources:
            PageEvidence.objects.create(page=page, material=source, material_version=source.current_version)
        version = page.current_version
        version.embedding = [0.3, 0.4]
        version.save(update_fields=["embedding"])
        chunk = PageChunk.objects.create(page=page, version=version, idx=0, text="index", embedding=[0.2, 0.5])
        pages.append((version, chunk))

    index = mocker.spy(staging, "cascade")
    material_id = primary.pk
    with transaction.atomic():
        handle_material_deletion(primary)
        if rollback:
            transaction.set_rollback(True)

    index.assert_not_called()
    assert Material.objects.filter(pk=material_id).exists() is rollback
    for (version, chunk), retained in zip(pages, [rollback, True], strict=True):
        version.refresh_from_db()
        chunk.refresh_from_db()
        assert version.embedding == ([0.3, 0.4] if retained else [])
        assert chunk.embedding == ([0.2, 0.5] if retained else [])
