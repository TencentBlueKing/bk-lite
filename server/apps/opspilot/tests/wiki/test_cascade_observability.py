import pytest


def _kb():
    from apps.opspilot.tests.wiki.factories import WikiFactory

    return WikiFactory().bootstrapped_knowledge_base(name="kb", team=[1])


def _page(kb, title="Page", body="# Title\n\ncontent"):
    from apps.opspilot.services.wiki.page_service import create_manual_page

    return create_manual_page(kb, page_type="concept", title=title, body=body, created_by="tester")


@pytest.mark.django_db
def test_cascade_returns_stage_statuses_and_errors(monkeypatch):
    from apps.opspilot.services.wiki import cascade_service

    kb = _kb()
    page = _page(kb)

    logged = []
    monkeypatch.setattr(cascade_service, "index_version", lambda *args, **kwargs: True)
    monkeypatch.setattr(cascade_service, "reindex_page_chunks", lambda *args, **kwargs: 2)
    monkeypatch.setattr(cascade_service, "sweep_open_checks", lambda *args, **kwargs: 1)
    monkeypatch.setattr(cascade_service.logger, "exception", lambda *args, **kwargs: logged.append(args))

    result = cascade_service.cascade(kb, [page.id], event="build")

    assert logged == []
    assert result["status"] == "success"
    assert result["relations"] == 0
    assert result["indexed_pages"] == 1
    assert result["indexed_chunks"] == 2
    assert result["auto_resolved"] == 1
    assert result["stages"]["relations"] == {"status": "skipped", "reason": "generation_relations_already_materialized"}
    assert result["stages"]["page_embedding"] == {"status": "success", "count": 1}
    assert result["stages"]["chunk_embedding"] == {"status": "success", "count": 2}
    assert result["stages"]["check_sweep"] == {"status": "success", "count": 1}


@pytest.mark.django_db
def test_cascade_reports_index_failures_for_page_and_chunk_stages(monkeypatch):
    from apps.opspilot.services.wiki import cascade_service

    kb = _kb()
    page = _page(kb)

    def fail_index(*args, **kwargs):
        raise RuntimeError("embedding endpoint down")

    logged = []
    monkeypatch.setattr(cascade_service, "index_version", fail_index)
    monkeypatch.setattr(cascade_service, "sweep_open_checks", lambda *args, **kwargs: 0)
    monkeypatch.setattr(cascade_service.logger, "exception", lambda *args, **kwargs: logged.append(args))

    result = cascade_service.cascade(kb, [page.id], event="build")

    assert logged
    assert result["status"] == "partial"
    assert result["stages"]["page_embedding"] == {"status": "failed", "error": "索引服务调用失败"}
    assert result["stages"]["chunk_embedding"] == {"status": "failed", "error": "索引服务调用失败"}


@pytest.mark.django_db
def test_cascade_can_retry_only_selected_maintenance_stage(monkeypatch):
    from apps.opspilot.services.wiki import cascade_service

    kb = _kb()
    page = _page(kb)
    calls = []

    monkeypatch.setattr(cascade_service, "reindex_page_chunks", lambda *args, **kwargs: pytest.fail("chunk index should not run"))
    monkeypatch.setattr(cascade_service, "sweep_open_checks", lambda *args, **kwargs: pytest.fail("check sweep should not run"))

    def fake_index(version, embed_provider):
        calls.append((version.id, embed_provider))
        return True

    monkeypatch.setattr(cascade_service, "index_version", fake_index)

    result = cascade_service.cascade(kb, [page.id], event="maintenance_retry", stages=["page_embedding"])

    assert calls == [(page.current_version_id, None)]
    assert result["status"] == "success"
    assert result["indexed_pages"] == 1
    assert result["indexed_chunks"] == 0
    assert result["stages"] == {"page_embedding": {"status": "success", "count": 1}}


@pytest.mark.django_db
def test_cascade_reports_check_sweep_failure(monkeypatch):
    from apps.opspilot.services.wiki import cascade_service

    kb = _kb()
    page = _page(kb)

    def fail_sweep(*args, **kwargs):
        raise RuntimeError("check scan failed")

    logged = []
    monkeypatch.setattr(cascade_service, "index_version", lambda *args, **kwargs: True)
    monkeypatch.setattr(cascade_service, "reindex_page_chunks", lambda *args, **kwargs: 1)
    monkeypatch.setattr(cascade_service, "sweep_open_checks", fail_sweep)
    monkeypatch.setattr(cascade_service.logger, "exception", lambda *args, **kwargs: logged.append(args))

    result = cascade_service.cascade(kb, [page.id], event="build")

    assert logged
    assert result["status"] == "partial"
    assert result["stages"]["check_sweep"] == {"status": "failed", "error": "维护阶段执行失败"}


@pytest.mark.django_db
def test_cascade_reports_deleted_page_prune_failure(monkeypatch):
    from apps.opspilot.services.wiki import cascade_service

    kb = _kb()
    page = _page(kb)

    def fail_prune(*args, **kwargs):
        raise RuntimeError("prune failed")

    logged = []
    monkeypatch.setattr(cascade_service, "clear_page_vectors", lambda *args, **kwargs: 1)
    monkeypatch.setattr(cascade_service, "sweep_open_checks", lambda *args, **kwargs: 0)
    monkeypatch.setattr(cascade_service, "drop_page_references", fail_prune)
    monkeypatch.setattr(cascade_service.logger, "exception", lambda *args, **kwargs: logged.append(args))

    result = cascade_service.cascade(kb, [page.id], event="page_delete", prune_deleted_pages=True)

    assert logged
    assert result["status"] == "partial"
    assert result["stages"]["deleted_page_prune"] == {"status": "failed", "error": "维护阶段执行失败"}


@pytest.mark.django_db
def test_build_from_material_persists_cascade_maintenance(monkeypatch):
    from apps.opspilot.tests.wiki.factories import WikiFactory
    from apps.opspilot.services.wiki import build_service, generation_material_build_service

    kb = WikiFactory().bootstrapped_knowledge_base(name="kb", team=[1], purpose_md="# P", schema_md="# S")
    material = WikiFactory().ready_material(knowledge_base=kb, name="source", material_type="text", text_content="body")
    maintenance = {
        "status": "success",
        "event": "build",
        "stages": {"page_embedding": {"status": "success", "count": 1}},
    }

    monkeypatch.setattr(
        generation_material_build_service,
        "generate_material_pages_with_budget",
        lambda *args, **kwargs: [{"page_type": "concept", "title": "Generated", "tags": [], "body": "Body"}],
    )
    monkeypatch.setattr(generation_material_build_service, "enrich_staged_pages", lambda *args, **kwargs: None)
    monkeypatch.setattr(generation_material_build_service, "material_overview_hook", lambda *args, **kwargs: lambda candidate: None)
    monkeypatch.setattr("apps.opspilot.services.wiki.build_generation_service.cascade", lambda *args, **kwargs: maintenance)

    record = build_service.build_from_material(material, llm_model_id=1)

    record.refresh_from_db()
    assert record.status == "success"
    assert record.maintenance["stages"] == maintenance["stages"]
    assert record.maintenance["generation_relations"]["generation_id"] == record.generations.get(status="active").pk


@pytest.mark.django_db
def test_rebuild_knowledge_base_persists_cascade_maintenance(monkeypatch):
    from apps.opspilot.tests.wiki.factories import WikiFactory
    from apps.opspilot.services.wiki import rebuild_service

    kb = WikiFactory().bootstrapped_knowledge_base(name="kb", team=[1], purpose_md="# P", schema_md="# S")
    WikiFactory().ready_material(knowledge_base=kb, name="source", material_type="text", text_content="body")
    maintenance = {
        "status": "success",
        "event": "build",
        "stages": {"chunk_embedding": {"status": "success", "count": 3}},
    }

    monkeypatch.setattr("apps.opspilot.services.wiki.build_generation_service.cascade", lambda *args, **kwargs: maintenance)

    record = rebuild_service.rebuild_knowledge_base(
        kb,
        llm_model_id=1,
        generator=lambda material: [{"page_type": "concept", "title": "Rebuilt", "tags": [], "body": "Body"}],
    )

    record.refresh_from_db()
    assert record.status == "success"
    assert record.maintenance["stages"] == maintenance["stages"]
    assert record.maintenance["generation_relations"]["generation_id"] == record.generations.get(status="active").pk


@pytest.mark.django_db
def test_material_deletion_records_generation_relations_and_clears_invalidated_vectors(monkeypatch):
    from apps.opspilot.models import Material, PageEvidence
    from apps.opspilot.services.wiki import update_service
    from apps.opspilot.tests.wiki.factories import WikiFactory

    kb = _kb()
    material = WikiFactory().ready_material(knowledge_base=kb, name="source")
    page = _page(kb)
    PageEvidence.objects.create(page=page, material=material)
    cleared = []
    monkeypatch.setattr("apps.opspilot.services.wiki.embedding_service.clear_page_vectors", lambda ids: cleared.append(list(ids)))

    record = update_service.handle_material_deletion(material)

    kb.refresh_from_db()
    page.refresh_from_db()
    record.refresh_from_db()
    assert not Material.objects.filter(pk=material.pk).exists()
    assert page.status == "source_invalid"
    assert cleared == [[page.pk]]
    assert record.status == "success"
    assert record.maintenance["generation_relations"]["generation_id"] == kb.active_generation_id
    assert record.affected_pages == [page.pk]


@pytest.mark.django_db
def test_material_deletion_rolls_back_when_vector_clear_fails(monkeypatch):
    from apps.opspilot.models import Material, PageEvidence
    from apps.opspilot.services.wiki import update_service
    from apps.opspilot.tests.wiki.factories import WikiFactory

    kb = _kb()
    material = WikiFactory().ready_material(knowledge_base=kb, name="source")
    page = _page(kb)
    PageEvidence.objects.create(page=page, material=material)
    kb.refresh_from_db()
    previous_generation_id = kb.active_generation_id

    def fail_clear(_ids):
        raise RuntimeError("vector clear failed")

    monkeypatch.setattr("apps.opspilot.services.wiki.embedding_service.clear_page_vectors", fail_clear)

    with pytest.raises(RuntimeError, match="vector clear failed"):
        update_service.handle_material_deletion(material)

    kb.refresh_from_db()
    page.refresh_from_db()
    assert Material.objects.filter(pk=material.pk).exists()
    assert PageEvidence.objects.filter(page=page, material=material).exists()
    assert page.status == "active"
    assert kb.active_generation_id == previous_generation_id


@pytest.mark.django_db
def test_accept_candidate_publishes_current_version_without_decision_record():
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.services.wiki import check_service

    kb = _kb()
    page = _page(kb, body="old body")
    source_record = BuildRecord.objects.create(
        knowledge_base=kb, trigger="material_update", status="success", stage="done"
    )
    check = check_service.create_candidate(
        page, body="new body", reason="资料更新", check_type="material_update", build_record=source_record
    )
    old_generation_id = kb.active_generation_id

    accepted = check_service.accept_candidate(check)

    kb.refresh_from_db()
    page.refresh_from_db()
    check.refresh_from_db()
    source_record.refresh_from_db()
    assert check.status == "resolved"
    assert page.current_version_id == accepted.id
    assert accepted.body == "new body"
    assert kb.active_generation_id != old_generation_id
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="decision").exists()
    assert source_record.maintenance == {}


@pytest.mark.django_db
def test_decide_check_auto_resolves_incomplete_frozen_context_without_publishing():
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.services.wiki import check_service

    kb = _kb()
    page = _page(kb, body="old body")
    check = check_service.create_candidate(
        page, body="new body", reason="new material", check_type="material_update"
    )
    candidate_id = check.candidate_version_id
    kb.refresh_from_db()
    old_generation_id = kb.active_generation_id

    rule = check_service.decide_check(check, action="use_new", operator="reviewer")

    kb.refresh_from_db()
    page.refresh_from_db()
    check.refresh_from_db()
    assert rule is None
    assert check.status == "auto_resolved"
    assert page.current_version.body == "old body"
    assert page.current_version_id != candidate_id
    assert kb.active_generation_id == old_generation_id
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="decision").exists()


@pytest.mark.django_db
def test_page_identity_merge_publishes_archived_source_without_deferred_maintenance():
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.services.wiki import check_service

    kb = _kb()
    target = _page(kb, title="Canonical", body="target")
    source = _page(kb, title="Alias", body="source")
    check = check_service.ensure_check(
        kb, "duplicate", target, related={"pages": [source.id, target.id], "canonical_title": target.title}
    )[0]
    old_generation_id = kb.active_generation_id

    rule = check_service.decide_check(check, action="merge", operator="reviewer")

    kb.refresh_from_db()
    target.refresh_from_db()
    source.refresh_from_db()
    check.refresh_from_db()
    assert rule is not None
    assert check.status == "resolved"
    assert source.status == "archived"
    assert target.status == "active"
    assert "source" in target.current_version.body
    assert kb.active_generation_id != old_generation_id
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="decision").exists()


@pytest.mark.django_db
def test_build_record_serializer_exposes_maintenance(api_client):
    from apps.opspilot.models import BuildRecord

    kb = _kb()
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="success",
        stage="done",
        maintenance={"status": "success", "stages": {"relations": {"status": "success", "count": 2}}},
    )

    response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/")

    assert response.status_code == 200, response.content
    assert response.json()["data"]["maintenance"] == record.maintenance


@pytest.mark.django_db
def test_build_record_retry_maintenance_replays_cascade_and_updates_record(api_client, monkeypatch):
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.viewsets import wiki_page_view

    kb = _kb()
    page = _page(kb, "RetryTarget")
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        affected_pages=[page.id],
        maintenance={
            "status": "partial",
            "event": "build",
            "affected_page_ids": [page.id],
            "stages": {"page_embedding": {"status": "failed", "error": "embed failed"}},
        },
    )
    calls = []
    maintenance = {
        "status": "success",
        "event": "maintenance_retry",
        "affected_page_ids": [page.id],
        "stages": {"page_embedding": {"status": "success", "count": 1}},
    }

    def fake_cascade(knowledge_base, affected_page_ids, event, **kwargs):
        calls.append((knowledge_base.id, affected_page_ids, event, kwargs))
        return maintenance

    monkeypatch.setattr(wiki_page_view, "cascade", fake_cascade)

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry_maintenance/", {}, format="json")

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["status"] == "success"
    assert data["maintenance"] == maintenance
    assert data["inputs"]["maintenance_retry_of"] == "build"
    assert calls == [(kb.id, [page.id], "maintenance_retry", {})]
    record.refresh_from_db()
    assert record.status == "success"
    assert record.maintenance == maintenance


@pytest.mark.django_db
def test_build_record_retry_maintenance_retries_selected_stages_and_preserves_other_stage_status(api_client, monkeypatch):
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.viewsets import wiki_page_view

    kb = _kb()
    page = _page(kb, "RetryTarget")
    previous_maintenance = {
        "status": "partial",
        "event": "build",
        "affected_page_ids": [page.id],
        "stages": {
            "relations": {"status": "success", "count": 3},
            "page_embedding": {"status": "failed", "error": "page embed failed"},
            "chunk_embedding": {"status": "failed", "error": "chunk embed failed"},
        },
        "relations": 3,
        "indexed_pages": 0,
        "indexed_chunks": 0,
    }
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        affected_pages=[page.id],
        maintenance=previous_maintenance,
    )
    calls = []
    retry_maintenance = {
        "status": "success",
        "event": "maintenance_retry",
        "affected_page_ids": [page.id],
        "stages": {"page_embedding": {"status": "success", "count": 1}},
        "indexed_pages": 1,
        "indexed_chunks": 0,
    }

    def fake_cascade(knowledge_base, affected_page_ids, event, **kwargs):
        calls.append((knowledge_base.id, affected_page_ids, event, kwargs))
        return retry_maintenance

    monkeypatch.setattr(wiki_page_view, "cascade", fake_cascade)

    response = api_client.post(
        f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry_maintenance/",
        {"stages": ["page_embedding"]},
        format="json",
    )

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert calls == [(kb.id, [page.id], "maintenance_retry", {"stages": ["page_embedding"]})]
    assert data["status"] == "partial"
    assert data["maintenance"]["status"] == "partial"
    assert data["maintenance"]["stages"]["relations"] == {"status": "success", "count": 3}
    assert data["maintenance"]["stages"]["page_embedding"] == {"status": "success", "count": 1}
    assert data["maintenance"]["stages"]["chunk_embedding"] == {"status": "failed", "error": "chunk embed failed"}
    assert data["maintenance"]["indexed_pages"] == 1
    assert data["maintenance"]["indexed_chunks"] == 0
    assert data["inputs"]["maintenance_retry_stages"] == ["page_embedding"]
    record.refresh_from_db()
    assert record.status == "partial"
    assert record.maintenance["stages"]["chunk_embedding"]["status"] == "failed"


@pytest.mark.django_db
def test_build_record_batch_retry_maintenance_retries_selected_records_and_skips_empty_records(api_client, monkeypatch):
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.viewsets import wiki_page_view

    kb = _kb()
    page_one = _page(kb, "BatchRetryOne")
    page_two = _page(kb, "BatchRetryTwo")
    retry_one = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        affected_pages=[page_one.id],
        maintenance={
            "status": "partial",
            "event": "build",
            "affected_page_ids": [page_one.id],
            "stages": {"chunk_embedding": {"status": "failed", "error": "chunk one"}},
        },
    )
    retry_two = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        affected_pages=[page_two.id],
        maintenance={
            "status": "partial",
            "event": "build",
            "affected_page_ids": [page_two.id],
            "stages": {"chunk_embedding": {"status": "failed", "error": "chunk two"}},
        },
    )
    skipped = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        maintenance={"status": "partial", "stages": {"chunk_embedding": {"status": "failed", "error": "empty"}}},
    )
    calls = []

    def fake_cascade(knowledge_base, affected_page_ids, event, **kwargs):
        calls.append((knowledge_base.id, affected_page_ids, event, kwargs))
        return {
            "status": "success",
            "event": "maintenance_retry",
            "affected_page_ids": affected_page_ids,
            "stages": {"chunk_embedding": {"status": "success", "count": len(affected_page_ids)}},
            "indexed_chunks": len(affected_page_ids),
        }

    monkeypatch.setattr(wiki_page_view, "cascade", fake_cascade)

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/build_record/batch_retry_maintenance/",
        {"knowledge_base": kb.id, "ids": [retry_one.id, retry_two.id, skipped.id], "stages": ["chunk_embedding"]},
        format="json",
    )

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["retried"] == 2
    assert data["skipped"] == 1
    assert data["skipped_ids"] == [skipped.id]
    assert [item["id"] for item in data["items"]] == [retry_one.id, retry_two.id]
    assert calls == [
        (kb.id, [page_one.id], "maintenance_retry", {"stages": ["chunk_embedding"]}),
        (kb.id, [page_two.id], "maintenance_retry", {"stages": ["chunk_embedding"]}),
    ]
    retry_one.refresh_from_db()
    retry_two.refresh_from_db()
    skipped.refresh_from_db()
    assert retry_one.status == "success"
    assert retry_two.maintenance["stages"]["chunk_embedding"] == {"status": "success", "count": 1}
    assert retry_one.inputs["maintenance_retry_stages"] == ["chunk_embedding"]
    assert skipped.status == "partial"


@pytest.mark.django_db
def test_build_record_retry_maintenance_rejects_record_without_affected_pages(api_client, monkeypatch):
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.viewsets import wiki_page_view

    kb = _kb()
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        maintenance={"status": "partial", "stages": {"relations": {"status": "failed", "error": "boom"}}},
    )
    monkeypatch.setattr(wiki_page_view, "cascade", lambda *args, **kwargs: pytest.fail("empty retry should not cascade"))

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry_maintenance/", {}, format="json")

    assert response.status_code == 400
    assert "受影响页面" in response.json()["message"]


@pytest.mark.django_db
def test_rebuild_clears_archived_page_vectors_before_activation(monkeypatch):
    from apps.opspilot.models import KnowledgePage
    from apps.opspilot.services.wiki import generation_rebuild_service, rebuild_service
    from apps.opspilot.tests.wiki.factories import WikiFactory

    kb = _kb()
    WikiFactory().ready_material(knowledge_base=kb, name="source", text_content="facts")
    from apps.opspilot.services.wiki.page_service import create_manual_page

    archived_page = create_manual_page(kb, "concept", "ArchivedAI", body="old", contribution="ai")
    cleared = []
    monkeypatch.setattr(generation_rebuild_service, "clear_page_vectors", lambda ids: cleared.append(list(ids)))
    monkeypatch.setattr("apps.opspilot.services.wiki.build_generation_service.cascade", lambda *args, **kwargs: {
        "status": "success", "event": "build", "affected_page_ids": list(args[1]),
        "stages": {"page_embedding": {"status": "success", "count": len(args[1])}},
    })

    record = rebuild_service.rebuild_knowledge_base(
        kb,
        generator=lambda material: [
            {"page_type": "concept", "title": "Generated", "tags": [], "body": "fresh"}
        ],
    )

    archived_page.refresh_from_db()
    kb.refresh_from_db()
    generated_page = KnowledgePage.objects.get(knowledge_base=kb, title="Generated")
    assert cleared == [[archived_page.id]]
    assert archived_page.status == "archived"
    assert generated_page.status == "active"
    assert record.status == "success"
    assert record.generations.get(status="active").pk == kb.active_generation_id
    assert set(record.affected_pages) == {generated_page.id, archived_page.id}
    assert record.maintenance["affected_page_ids"] == [generated_page.id]


@pytest.mark.django_db
def test_material_delete_clears_only_invalidated_pages_and_preserves_shared_pages(monkeypatch):
    from apps.opspilot.models import Material, PageEvidence
    from apps.opspilot.services.wiki import update_service
    from apps.opspilot.tests.wiki.factories import WikiFactory

    kb = _kb()
    removed = WikiFactory().ready_material(knowledge_base=kb, name="removed")
    remaining = WikiFactory().ready_material(knowledge_base=kb, name="remaining")
    invalidated_page = _page(kb, title="Invalidated")
    shared_page = _page(kb, title="Shared")
    PageEvidence.objects.create(page=invalidated_page, material=removed)
    PageEvidence.objects.create(page=shared_page, material=removed)
    PageEvidence.objects.create(page=shared_page, material=remaining)
    cleared = []
    monkeypatch.setattr("apps.opspilot.services.wiki.embedding_service.clear_page_vectors", lambda ids: cleared.append(list(ids)))

    record = update_service.handle_material_deletion(removed, operator="admin")

    invalidated_page.refresh_from_db()
    shared_page.refresh_from_db()
    assert not Material.objects.filter(pk=removed.pk).exists()
    assert invalidated_page.status == "source_invalid"
    assert shared_page.status == "active"
    assert PageEvidence.objects.filter(page=shared_page, material=remaining).exists()
    assert cleared == [[invalidated_page.pk]]
    assert set(record.affected_pages) == {invalidated_page.pk, shared_page.pk}
    assert record.counts["unchanged"] == 1


@pytest.mark.django_db
def test_two_candidate_acceptances_preserve_source_build_maintenance():
    from apps.opspilot.models import BuildRecord
    from apps.opspilot.services.wiki import check_service

    kb = _kb()
    first_page = _page(kb, title="first", body="old first")
    second_page = _page(kb, title="second", body="old second")
    original_maintenance = {
        "status": "partial",
        "event": "build",
        "affected_page_ids": [first_page.id, second_page.id],
        "stages": {"page_embedding": {"status": "failed", "error": "provider down"}},
    }
    source_record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_update",
        status="partial",
        stage="done",
        affected_pages=[first_page.id, second_page.id],
        maintenance=original_maintenance,
    )
    first_check = check_service.create_candidate(
        first_page, body="new first", reason="update", check_type="material_update", build_record=source_record
    )
    second_check = check_service.create_candidate(
        second_page, body="new second", reason="update", check_type="material_update", build_record=source_record
    )

    check_service.accept_candidate(first_check)
    check_service.accept_candidate(second_check)

    first_page.refresh_from_db()
    second_page.refresh_from_db()
    source_record.refresh_from_db()
    assert first_page.current_version.body == "new first"
    assert second_page.current_version.body == "new second"
    assert source_record.maintenance == original_maintenance
    assert source_record.status == "partial"
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="decision").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("owner", ["check", "rule"])
def test_decision_after_commit_failure_has_one_safe_traceback(owner, monkeypatch, django_capture_on_commit_callbacks, caplog):
    import logging
    from types import SimpleNamespace

    from apps.opspilot.models import CheckItem
    from apps.opspilot.services.wiki import check_service

    kb = _kb()
    calls = []
    error = RuntimeError("maintenance SENTINEL_PRIVATE_TEXT")

    def fail_cascade(knowledge_base, affected_pages, event, **kwargs):
        calls.append((knowledge_base.pk, affected_pages, event, kwargs))
        raise error

    monkeypatch.setattr(check_service, "cascade", fail_cascade)
    with django_capture_on_commit_callbacks(execute=True):
        if owner == "check":
            target = CheckItem.objects.create(knowledge_base=kb, check_type="duplicate", status="resolved")
            schedule = check_service._schedule_check_maintenance
        else:
            target = SimpleNamespace(id=7, action="merge", knowledge_base=kb, knowledge_base_id=kb.id)
            schedule = check_service._schedule_rule_replay_maintenance
        record = schedule(target, [1, 2, 1], "merge_duplicate", deleted_titles=["标题", "标题"])
        assert calls == []
        assert record.status == "running"

    record.refresh_from_db()
    assert calls == [(kb.id, [1, 2], "merge_duplicate", {"deleted_titles": ["标题"]})]
    assert record.status == "failed"
    assert record.progress == 100
    assert record.errors == ["维护阶段执行失败"]
    assert record.maintenance["status"] == "partial"
    if owner == "check":
        assert "deleted_titles" not in record.maintenance
        target.refresh_from_db()
        assert target.related["maintenance"] == {"build_record_id": record.id, "status": "partial"}
    else:
        assert record.maintenance["deleted_titles"] == ["标题"]
        assert not CheckItem.objects.filter(knowledge_base=kb).exists()

    [failure] = [item for item in caplog.records if item.name == "opspilot" and item.levelno == logging.ERROR]
    assert failure.msg == (
        "event=wiki_decision_maintenance_failed kb_id=%s record_id=%s owner=%s owner_id=%s source_record_id=%s failed_stage=%s error_type=%s"
    )
    assert failure.args == (kb.pk, record.id, owner, target.id, "-", "cascade", "RuntimeError")
    assert failure.getMessage() == (
        f"event=wiki_decision_maintenance_failed kb_id={kb.id} record_id={record.id} owner={owner} owner_id={target.id} "
        "source_record_id=- failed_stage=cascade error_type=RuntimeError"
    )
    assert failure.exc_info[2] is error.__traceback__
    assert "SENTINEL_PRIVATE_TEXT" not in logging.Formatter().format(failure)
    assert "SENTINEL_PRIVATE_TEXT" not in caplog.text


@pytest.mark.django_db
def test_rolled_back_decision_discards_maintenance_callback(mocker, django_capture_on_commit_callbacks):
    from django.db import transaction

    from apps.opspilot.models import BuildRecord, CheckItem
    from apps.opspilot.services.wiki import check_service

    check = CheckItem.objects.create(knowledge_base=_kb(), check_type="duplicate", status="resolved")
    cascade = mocker.patch.object(check_service, "cascade")
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        with transaction.atomic():
            record = check_service._schedule_check_maintenance(check, [1], "merge_duplicate")
            transaction.set_rollback(True)
    assert not callbacks
    cascade.assert_not_called()
    assert not BuildRecord.objects.filter(pk=record.pk).exists()
    check.refresh_from_db()
    assert "maintenance" not in check.related
