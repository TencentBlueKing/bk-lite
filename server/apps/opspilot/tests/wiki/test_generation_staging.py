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
    mocker.patch.object(staging, "material_fingerprint", return_value={"material_id": 3})
    mocker.patch.object(decision_service, "build_participants_from_page_evidence", return_value=[{"material_id": 3, "content_hash": "a"}])
    create = mocker.patch.object(candidate_adapter_contract.DjangoKnowledgeCandidateAdapter, "create_body_conflict")
    page = SimpleNamespace(pk=1, knowledge_base_id=2, current_version_id=7)
    member = SimpleNamespace(page_version_id=frozen_id) if frozen_id else None
    context = SimpleNamespace(structure_fingerprint="fingerprint", candidate_generation_id=12)
    staging.stage_body_candidate(page, member, object(), SimpleNamespace(pk=8), context, "draft", "user", full_rebuild=rebuild)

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
