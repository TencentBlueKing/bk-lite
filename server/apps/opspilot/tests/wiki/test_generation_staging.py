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
