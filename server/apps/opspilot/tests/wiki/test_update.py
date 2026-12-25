from types import SimpleNamespace

import pytest

from apps.opspilot.services.wiki.wiki_budget_service import new_material_call_budget


def _kb():
    from apps.opspilot.tests.wiki.factories import WikiFactory

    return WikiFactory().bootstrapped_knowledge_base(name="kb", team=[1])


def _material(kb):
    from apps.opspilot.tests.wiki.factories import WikiFactory

    return WikiFactory().ready_material(knowledge_base=kb, name="m", text_content="new facts")


def _page(kb, title, contribution, body="old"):
    from apps.opspilot.services.wiki.page_service import create_manual_page

    return create_manual_page(kb, "concept", title, body=body, contribution=contribution)


@pytest.mark.django_db
def test_ai_page_also_goes_to_review():
    """全部人工审批:纯 AI 页面的资料更新也不再自动生效,改为生成候选 + 检查项。"""
    from apps.opspilot.models import CheckItem
    from apps.opspilot.services.wiki.update_service import apply_material_update

    kb = _kb()
    material = _material(kb)
    page = _page(kb, "A", "ai", body="ai-old")
    action, check = apply_material_update(page, "new body", material=material, operator="sys")

    assert action == "pending_review"
    page.refresh_from_db()
    assert page.current_version.body == "ai-old"  # 不自动覆盖,当前有效版本不变
    assert check.status == "open"
    assert check.candidate_version.body == "new body"
    assert CheckItem.objects.filter(knowledge_base=kb, check_type="material_update").count() == 1


@pytest.mark.django_db
def test_human_page_goes_to_review_without_polluting_current():
    from apps.opspilot.models import CheckItem
    from apps.opspilot.services.wiki.update_service import apply_material_update

    kb = _kb()
    material = _material(kb)
    page = _page(kb, "B", "human", body="human-written")
    action, check = apply_material_update(page, "ai-rewrite", material=material, operator="sys")

    assert action == "pending_review"
    page.refresh_from_db()
    assert page.current_version.body == "human-written"  # 当前有效版本未被污染
    assert check.status == "open"
    assert check.candidate_version.body == "ai-rewrite"
    assert CheckItem.objects.filter(knowledge_base=kb, check_type="material_update").count() == 1


@pytest.mark.django_db
def test_propose_update_ai_publishes_and_human_goes_to_review():
    """AI 页面自动发布新代次；人工页面保持原文并生成待决候选。"""
    from apps.opspilot.models import CheckItem, PageEvidence
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    mat = _material(kb)
    ai_page = _page(kb, "AI", "ai", body="ai-kept")
    human_page = _page(kb, "H", "mixed", body="kept")
    PageEvidence.objects.create(page=ai_page, material=mat)
    PageEvidence.objects.create(page=human_page, material=mat)

    build = propose_update(mat, generator=lambda p, m: f"NEW {p.title}")

    assert build.counts == {"new": 0, "updated": 1, "unchanged": 0, "pending_review": 1}
    ai_page.refresh_from_db()
    human_page.refresh_from_db()
    assert ai_page.current_version.body == "NEW AI"
    assert human_page.current_version.body == "kept"
    assert CheckItem.objects.filter(
        knowledge_base=kb, check_type="cannot_merge", status="open", candidate_version__page=human_page
    ).exists()


@pytest.fixture
def update_prompts(monkeypatch):
    from apps.opspilot.services.wiki import build_service

    model = SimpleNamespace(openai_api_base="https://fixture.invalid", openai_api_key="fixture", model_name="model", vendor_id=None)
    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: model)
    prompts = []

    def fake_invoke(request, messages):
        prompts.append(messages[0]["content"])
        return "new body"

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fake_invoke)
    return prompts


def test_default_generator_uses_parsed_markdown_and_llm(monkeypatch, update_prompts):
    from apps.opspilot.services.wiki import update_service

    page = SimpleNamespace(pk=1, page_type="concept", title="重启服务", current_version_id=1, current_version=SimpleNamespace(body="old body"))
    material = SimpleNamespace(ai_summary="summary", text_content="text")
    monkeypatch.setattr(update_service, "load_parsed_markdown", lambda material: "parsed markdown")

    budget = new_material_call_budget(1)
    assert update_service._default_generator(page, material, llm_model_id=1, budget=budget) == "new body"
    assert "parsed markdown" in update_prompts[0]
    assert "old body" in update_prompts[0]


def test_default_generator_uses_full_current_and_material_text(monkeypatch, update_prompts):
    from apps.opspilot.services.wiki import update_service

    current_tail = "CURRENT_TAIL_SHOULD_NOT_BE_DROPPED"
    material_tail = "MATERIAL_TAIL_SHOULD_NOT_BE_DROPPED"
    page = SimpleNamespace(
        pk=1,
        page_type="concept",
        title="长文档页面",
        current_version_id=1,
        current_version=SimpleNamespace(body=("current\n" * 900) + current_tail),
    )
    material = SimpleNamespace(ai_summary="", text_content="fallback")
    monkeypatch.setattr(update_service, "load_parsed_markdown", lambda material: ("material\n" * 1200) + material_tail)

    budget = new_material_call_budget(1)
    assert update_service._default_generator(page, material, llm_model_id=1, budget=budget) == "new body"
    assert current_tail in update_prompts[0]
    assert material_tail in update_prompts[0]


def test_default_generator_returns_empty_without_model_or_when_llm_fails(monkeypatch):
    from apps.opspilot.services.wiki import build_service, update_service

    page = SimpleNamespace(pk=1, page_type="concept", title="T", current_version_id=None, current_version=None)
    material = SimpleNamespace(ai_summary="summary", text_content="text")
    assert update_service._default_generator(page, material, llm_model_id=None, budget=None) == ""

    monkeypatch.setattr(update_service, "load_parsed_markdown", lambda material: "")
    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: (_ for _ in ()).throw(RuntimeError("llm down")))
    assert update_service._default_generator(page, material, llm_model_id=1, budget=None) == ""
    with pytest.raises(build_service.BuildOutputInvalid, match="material_update_page:1"):
        update_service._default_generator(page, material, llm_model_id=1, budget=new_material_call_budget(1))


@pytest.mark.django_db
def test_propose_update_skips_empty_generated_body():
    from apps.opspilot.models import PageEvidence
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    material = _material(kb)
    page = _page(kb, "Skip", "ai", body="kept")
    PageEvidence.objects.create(page=page, material=material)

    build = propose_update(material, generator=lambda p, m: "  ")

    assert build.status == "success"
    assert build.counts == {"new": 0, "updated": 0, "unchanged": 0, "pending_review": 0}
    assert build.affected_pages == []


@pytest.mark.django_db
def test_propose_update_marks_build_failed_when_generator_raises():
    from apps.opspilot.models import BuildRecord, PageEvidence
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    material = _material(kb)
    page = _page(kb, "Boom", "ai", body="kept")
    PageEvidence.objects.create(page=page, material=material)

    def raise_error(page, material):
        raise RuntimeError("generator exploded")

    with pytest.raises(RuntimeError):
        propose_update(material, generator=raise_error)

    record = BuildRecord.objects.filter(knowledge_base=kb, trigger="material_update").latest("id")
    assert record.status == "failed"
    assert record.stage == "failed"
    assert record.errors == ["generator exploded"]


@pytest.mark.django_db
class TestUpdateView:
    def test_update_impact_reports_automatic_reassessment_without_predeclaring_approvals(self, api_client):
        from apps.opspilot.models import CheckItem, MaterialVersion, PageEvidence

        kb = _kb()
        mat = _material(kb)
        first = MaterialVersion.objects.create(material=mat, content_hash="old", content_locator="wiki/parsed/1/1/old.md")
        second = MaterialVersion.objects.create(material=mat, content_hash="new", content_locator="wiki/parsed/1/1/new.md")
        mat.current_version = second
        mat.content_hash = "new"
        mat.status = "updated"
        mat.save(update_fields=["current_version", "content_hash", "status", "updated_at"])
        ai_page = _page(kb, "AI", "ai", body="ai-kept")
        human_page = _page(kb, "Human", "mixed", body="human-kept")
        untouched = _page(kb, "Untouched", "ai", body="untouched")
        PageEvidence.objects.create(page=human_page, material=mat)
        PageEvidence.objects.create(page=ai_page, material=mat)

        r = api_client.get(f"/api/v1/opspilot/wiki_mgmt/material/{mat.id}/update_impact/")

        assert r.status_code == 200
        data = r.json()["data"]
        assert data["material_id"] == mat.id
        assert data["content_changed"] is True
        assert data["affected_count"] == 2
        assert data["pending_review_count"] == 0
        assert data["pending_review_pages"] == []
        assert all("仅知识结论冲突" in page["reason"] for page in data["affected_pages"])
        assert data["latest_version"]["id"] == second.id
        assert data["previous_version"]["id"] == first.id
        assert CheckItem.objects.filter(knowledge_base=kb, check_type="material_update").count() == 0
        ai_page.refresh_from_db()
        human_page.refresh_from_db()
        untouched.refresh_from_db()
        assert ai_page.current_version.body == "ai-kept"
        assert human_page.current_version.body == "human-kept"
        assert untouched.current_version.body == "untouched"

    def test_propose_update_endpoint_no_affected(self, api_client):
        kb = _kb()
        mat = _material(kb)
        r = api_client.post(f"/api/v1/opspilot/wiki_mgmt/material/{mat.id}/propose_update/", {}, format="json")
        assert r.status_code == 200
        assert r.json()["data"]["counts"]["updated"] == 0


@pytest.mark.django_db
def test_propose_update_freezes_material_versions_and_replays_without_duplicate():
    from apps.opspilot.models import CheckItem, MaterialVersion, PageEvidence, PageVersion
    from apps.opspilot.services.wiki.check_service import decide_check
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    material = _material(kb)
    old_material_version = MaterialVersion.objects.create(
        material=material,
        content_hash="old-hash",
    )
    new_material_version = MaterialVersion.objects.create(
        material=material,
        content_hash="new-hash",
    )
    material.current_version = new_material_version
    material.content_hash = new_material_version.content_hash
    material.save(update_fields=["current_version", "content_hash", "updated_at"])
    page = _page(kb, "Update", "mixed", body="kept body")
    PageEvidence.objects.create(
        page=page,
        material=material,
        material_version=old_material_version,
    )

    first = propose_update(
        material,
        operator="admin",
        generator=lambda page, material: "candidate body",
    )
    check = CheckItem.objects.get(
        knowledge_base=kb,
        check_type="cannot_merge",
        status="open",
    )

    assert first.counts["pending_review"] == 1
    assert {(item["material_id"], item["content_hash"]) for item in check.decision_context["participants"]} == {
        (material.id, old_material_version.content_hash),
        (material.id, new_material_version.content_hash),
    }
    assert check.decision_context["incoming"]["material_version_id"] == new_material_version.id

    rule = decide_check(check, "keep_current", operator="admin")
    version_count = PageVersion.objects.filter(page=page).count()
    second = propose_update(
        material,
        operator="admin",
        generator=lambda page, material: "candidate body",
    )

    assert second.counts == {"new": 0, "updated": 0, "unchanged": 1, "pending_review": 0}
    assert not CheckItem.objects.filter(knowledge_base=kb, status="open").exists()
    assert PageVersion.objects.filter(page=page).count() == version_count
    trace = second.inputs["source_trace"]["page_actions"][0]
    assert trace["decision_reused"] is True
    assert trace["rule_id"] == rule.id
    assert trace["action"] == "keep_current"
    page.refresh_from_db()
    assert page.current_version.body == "kept body"

    for _ in range(2):
        changed = propose_update(material, operator="admin", generator=lambda page, material: "another body")
        assert changed.counts["pending_review"] == 1
    next_check = CheckItem.objects.get(knowledge_base=kb, check_type="cannot_merge", status="open")
    assert next_check.candidate_version.body == "another body"
    assert next_check.decision_context["incoming"]["material_version_id"] == new_material_version.id


@pytest.mark.django_db
def test_apply_material_update_requires_material_context():
    from apps.opspilot.models import CheckItem, PageVersion
    from apps.opspilot.services.wiki.update_service import apply_material_update

    kb = _kb()
    page = _page(kb, "MissingContext", "mixed", body="kept")
    version_count = PageVersion.objects.filter(page=page).count()

    with pytest.raises(ValueError, match="material context is required"):
        apply_material_update(page, "candidate", operator="admin")

    assert not CheckItem.objects.filter(knowledge_base=kb).exists()
    assert PageVersion.objects.filter(page=page).count() == version_count


@pytest.mark.django_db
def test_propose_update_unchanged_refreshes_frozen_evidence_idempotently():
    from apps.opspilot.models import CheckItem, MaterialVersion, PageEvidence
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    material = _material(kb)
    old_version = MaterialVersion.objects.create(material=material, content_hash="old-hash")
    new_version = MaterialVersion.objects.create(material=material, content_hash="new-hash")
    material.current_version = new_version
    material.content_hash = new_version.content_hash
    material.save(update_fields=["current_version", "content_hash", "updated_at"])
    page = _page(kb, "UnchangedUpdate", "mixed", body="same body")
    evidence = PageEvidence.objects.create(
        page=page,
        material=material,
        material_version=old_version,
        locator="stable-locator",
    )

    first = propose_update(material, generator=lambda page, material: "same body")

    assert first.counts == {"new": 0, "updated": 0, "unchanged": 1, "pending_review": 0}
    evidence.refresh_from_db()
    assert evidence.material_version_id == old_version.id
    assert evidence.locator == "stable-locator"
    assert (
        PageEvidence.objects.filter(
            page=page,
            material=material,
            material_version=new_version,
        ).count()
        == 1
    )
    assert not CheckItem.objects.filter(knowledge_base=kb).exists()

    second = propose_update(material, generator=lambda page, material: "same body")

    assert second.counts["unchanged"] == 1
    assert PageEvidence.objects.filter(page=page, material=material).count() == 2
    assert (
        PageEvidence.objects.filter(
            page=page,
            material=material,
            material_version=new_version,
        ).count()
        == 1
    )
    evidence.refresh_from_db()
    assert evidence.material_version_id == old_version.id
    assert evidence.locator == "stable-locator"


@pytest.mark.django_db
def test_propose_update_after_use_new_attaches_exact_evidence_version():
    from apps.opspilot.models import CheckItem, MaterialVersion, PageEvidence
    from apps.opspilot.services.wiki.check_service import decide_check
    from apps.opspilot.services.wiki.update_service import propose_update

    kb = _kb()
    material = _material(kb)
    old_version = MaterialVersion.objects.create(material=material, content_hash="v1")
    new_version = MaterialVersion.objects.create(material=material, content_hash="v2")
    material.current_version = new_version
    material.content_hash = new_version.content_hash
    material.save(update_fields=["current_version", "content_hash", "updated_at"])
    page = _page(kb, "ExactEvidence", "mixed", body="version one")
    PageEvidence.objects.create(page=page, material=material, material_version=old_version)

    first = propose_update(material, generator=lambda page, material: "version two")
    assert first.counts["pending_review"] == 1
    check = CheckItem.objects.get(
        knowledge_base=kb,
        check_type="cannot_merge",
        status="open",
    )
    decide_check(check, "use_new", operator="admin")
    assert PageEvidence.objects.filter(page=page, material=material, material_version=new_version).count() == 1

    second = propose_update(material, generator=lambda page, material: "version two")

    assert second.counts == {
        "new": 0,
        "updated": 0,
        "unchanged": 1,
        "pending_review": 0,
    }
    assert PageEvidence.objects.filter(page=page, material=material).count() == 2
    assert (
        PageEvidence.objects.filter(
            page=page,
            material=material,
            material_version=new_version,
        ).count()
        == 1
    )
    assert (
        PageEvidence.objects.filter(
            page=page,
            material=material,
            material_version=old_version,
        ).count()
        == 1
    )
