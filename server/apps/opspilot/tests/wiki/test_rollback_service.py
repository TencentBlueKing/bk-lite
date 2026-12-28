import pytest

from apps.opspilot.models import WikiGeneration
from apps.opspilot.services.wiki.active_generation_query_service import page_queryset, page_snapshot
from apps.opspilot.services.wiki.page_service import create_manual_page, edit_page
from apps.opspilot.services.wiki.rollback_service import RollbackServiceError, execute_generation_rollback, preview_generation_rollback
from apps.opspilot.services.wiki.structure_service import bootstrap_knowledge_base

pytestmark = pytest.mark.django_db(transaction=True)


def _edited_kb(wiki_factory):
    knowledge_base = wiki_factory.knowledge_base()
    bootstrap_knowledge_base(knowledge_base, operator="admin")
    page = create_manual_page(
        knowledge_base,
        page_type="concept",
        title="回退页面",
        body="正文 v1",
        created_by="admin",
    )
    knowledge_base.refresh_from_db()
    target_generation = knowledge_base.active_generation
    edit_page(page, body="正文 v2", updated_by="admin")
    knowledge_base.refresh_from_db()
    return knowledge_base, page, target_generation


def _payload(knowledge_base, target_generation, *, confirm=False):
    return {
        "target_generation_id": target_generation.pk,
        "base_generation_id": knowledge_base.active_generation_id,
        "structure_version": knowledge_base.active_structure_revision.revision_no,
        "confirm_structure_restore": confirm,
    }


def test_compatible_rollback_creates_new_generation_and_restores_snapshot(wiki_factory):
    knowledge_base, page, target = _edited_kb(wiki_factory)
    payload = _payload(knowledge_base, target)

    preview = preview_generation_rollback(
        knowledge_base,
        {key: payload[key] for key in ("target_generation_id", "base_generation_id", "structure_version")},
    )
    result = execute_generation_rollback(knowledge_base, payload, operator="admin")

    knowledge_base.refresh_from_db()
    page.refresh_from_db()
    active = knowledge_base.active_generation
    snapshot = page_snapshot(page_queryset(knowledge_base).get(pk=page.pk), knowledge_base=knowledge_base)
    assert preview["outcome"] == "compatible"
    assert preview["allow_restore"] is False
    assert result["structure_result"]["restored"] is False
    assert active.pk != target.pk
    assert active.kind == "rollback"
    assert active.rollback_of_id == target.pk
    assert snapshot.body == "正文 v1"
    assert page.current_version_id == snapshot.page_version_id


def test_rollback_rejects_stale_base_without_creating_candidate(wiki_factory):
    knowledge_base, _page, target = _edited_kb(wiki_factory)
    generation_count = WikiGeneration.objects.filter(knowledge_base=knowledge_base).count()
    payload = _payload(knowledge_base, target)
    payload["base_generation_id"] = target.pk

    with pytest.raises(RollbackServiceError) as captured:
        execute_generation_rollback(knowledge_base, payload, operator="admin")

    knowledge_base.refresh_from_db()
    assert captured.value.code == "base_generation_conflict"
    assert captured.value.retryable is True
    assert WikiGeneration.objects.filter(knowledge_base=knowledge_base).count() == generation_count


def test_rollback_target_must_belong_to_same_knowledge_base(wiki_factory):
    knowledge_base, _page, _target = _edited_kb(wiki_factory)
    other, _other_page, other_target = _edited_kb(wiki_factory)
    payload = _payload(knowledge_base, other_target)

    with pytest.raises(RollbackServiceError) as captured:
        preview_generation_rollback(
            knowledge_base,
            {key: payload[key] for key in ("target_generation_id", "base_generation_id", "structure_version")},
        )

    assert other.pk != knowledge_base.pk
    assert captured.value.code == "rollback_target_not_found"


def test_rollback_retains_issue_order_and_prefers_target_blocker_over_current_drift():
    from apps.opspilot.services.wiki.generation_consistency_contract import (
        RollbackCompatibility,
        RollbackDirectorySnapshot,
        RollbackIssueCode,
        RollbackStructureFacts,
        compare_rollback_structure,
    )

    def snapshot(key, title, status="active"):
        return RollbackDirectorySnapshot(1, key, status, True, (key,), (title,))

    facts = RollbackStructureFacts(
        knowledge_base_id=1,
        target_generation_id=10,
        target_generation_knowledge_base_id=1,
        target_generation_status="superseded",
        target_generation_retained=True,
        target_structure_revision_id=20,
        target_structure_version=2,
        current_structure_revision_id=21,
        current_structure_version=3,
        referenced_directory_keys=("b", "a", "b"),
        target_directories=(snapshot("b", "old"), snapshot("a", "retired", "retired")),
        current_directories=(snapshot("a", "renamed"), snapshot("b", "new")),
    )
    decision = compare_rollback_structure(facts)
    assert decision.outcome is RollbackCompatibility.BLOCKED
    assert [(issue.code, issue.directory_key, issue.target_path, issue.current_path, issue.restorable) for issue in decision.issues] == [
        (RollbackIssueCode.TARGET_DIRECTORY_INACTIVE, "a", ("retired",), (), False),
        (RollbackIssueCode.DIRECTORY_DISPLAY_CHANGED, "b", ("old",), ("new",), True),
    ]


def test_rollback_preview_rejects_live_directory_cycle(wiki_factory):
    from apps.opspilot.models import WikiDirectory

    kb, page, target = _edited_kb(wiki_factory)
    WikiDirectory.objects.filter(pk=page.directory_id).update(parent_id=page.directory_id)
    request = _payload(kb, target)
    request.pop("confirm_structure_restore")

    with pytest.raises(RollbackServiceError) as captured:
        preview_generation_rollback(kb, request)

    assert captured.value.code == "current_structure_cycle"
    assert captured.value.details == {"directory_id": page.directory_id}
