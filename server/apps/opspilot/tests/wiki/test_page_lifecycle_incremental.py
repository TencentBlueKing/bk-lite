import pytest

from apps.opspilot.models import BuildRecord, CheckItem, KnowledgePage, Material
from apps.opspilot.services.wiki.page_service import edit_page


def _kb():
    from apps.opspilot.models import WikiKnowledgeBase

    return WikiKnowledgeBase.objects.create(name="kb", team=[1])


def _page(kb, title, body="", page_type="concept"):
    from apps.opspilot.services.wiki.page_service import create_manual_page

    return create_manual_page(kb, page_type=page_type, title=title, body=body, created_by="u")


def _write_identity(kb):
    kb.refresh_from_db()
    return {"base_generation_id": kb.active_generation_id, "structure_version": kb.active_structure_revision.revision_no}


def _archive(page):
    from apps.opspilot.services.wiki.directory_service import archive_pages

    return archive_pages(page.knowledge_base, page_ids=[page.pk], **_write_identity(page.knowledge_base))


@pytest.mark.django_db
def test_create_page_endpoint_runs_incremental_maintenance(monkeypatch, api_client):
    from apps.opspilot.models import PageRelation

    kb = _kb()
    target = _page(kb, "Target")

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/",
        {
            "knowledge_base": kb.id,
            "page_type": "concept",
            "title": "Source",
            "body": "See [[Target]].",
        },
        format="json",
    )

    assert response.status_code in (200, 201), response.content
    source_id = response.json()["data"]["id"]
    kb.refresh_from_db()
    assert PageRelation.objects.filter(generation=kb.active_generation, from_page_id=source_id, to_page=target, relation_type="reference").exists()


@pytest.mark.django_db
def test_save_answer_page_records_source_conversation():
    from apps.opspilot.services.wiki.page_service import save_answer_page

    kb = _kb()

    page = save_answer_page(
        knowledge_base=kb,
        page_type="concept",
        title="巡检结论",
        body="蓝鲸平台巡检正常。",
        tags=["qa", "巡检"],
        source_conversation_id="conv-1",
        source_message_id="msg-9",
        source_channel="bot",
        created_by="admin",
    )

    assert page.contribution == "mixed"
    assert page.update_method == "qa_answer"
    assert page.current_version.body == "蓝鲸平台巡检正常。"
    assert page.current_version.change_type == "qa_answer"
    assert page.current_version.meta_snapshot == {
        "source": {
            "type": "qa_answer",
            "conversation_id": "conv-1",
            "message_id": "msg-9",
            "channel": "bot",
        }
    }


@pytest.mark.django_db
def test_save_answer_endpoint_runs_incremental_maintenance(monkeypatch, api_client):
    kb = _kb()
    cascades = []

    def fake_cascade(knowledge_base, affected_page_ids=None, event="build", **kwargs):
        cascades.append((knowledge_base.id, affected_page_ids, event))

    monkeypatch.setattr("apps.opspilot.viewsets.wiki_page_view.cascade", fake_cascade)

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/save_answer/",
        {
            "knowledge_base": kb.id,
            "page_type": "entity",
            "title": "CMDB",
            "body": "CMDB 是配置平台。",
            "tags": ["qa"],
            "source_conversation_id": "conv-2",
            "source_message_id": "msg-3",
            "source_channel": "qa",
        },
        format="json",
    )

    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert data["title"] == "CMDB"
    assert data["contribution"] == "mixed"
    assert data["update_method"] == "qa_answer"
    assert cascades == [(kb.id, [data["id"]], "qa_answer_save")]


@pytest.mark.django_db
def test_save_answer_endpoint_legacy_candidate_flag_directly_admits_knowledge(
    monkeypatch,
    api_client,
):
    kb = _kb()
    cascades = []

    def fake_cascade(knowledge_base, affected_page_ids=None, event="build", **kwargs):
        cascades.append((knowledge_base.id, affected_page_ids, event))
        return {"status": "success", "event": event, "affected_page_ids": affected_page_ids or []}

    monkeypatch.setattr("apps.opspilot.viewsets.wiki_page_view.cascade", fake_cascade)

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/save_answer/",
        {
            "knowledge_base": kb.id,
            "page_type": "concept",
            "title": "巡检建议",
            "body": "建议补充蓝鲸平台巡检 FAQ。",
            "tags": ["qa"],
            "source_conversation_id": "conv-qa-1",
            "source_message_id": "msg-qa-2",
            "source_channel": "qa",
            "as_candidate": True,
        },
        format="json",
    )

    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert data["title"] == "巡检建议"
    assert data["status"] == "active"
    page = KnowledgePage.objects.get(id=data["id"])
    assert page.status == "active"
    assert page.current_version.body == "建议补充蓝鲸平台巡检 FAQ。"
    assert page.current_version.change_type == "qa_answer"
    assert page.current_version.meta_snapshot["source"]["conversation_id"] == "conv-qa-1"
    assert page.current_version.meta_snapshot["source"]["message_id"] == "msg-qa-2"
    assert not CheckItem.objects.filter(knowledge_base=kb, check_type="qa_answer_candidate").exists()
    assert cascades == [(kb.id, [page.id], "qa_answer_save")]


@pytest.mark.django_db
def test_save_answer_endpoint_requires_source_conversation(api_client):
    kb = _kb()

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/save_answer/",
        {
            "knowledge_base": kb.id,
            "page_type": "concept",
            "title": "无来源回答",
            "body": "缺少来源对话。",
            "source_message_id": "msg-1",
        },
        format="json",
    )

    assert response.status_code == 400, response.content
    assert response.json()["message"] == "source_conversation_id 必填"


@pytest.mark.django_db
def test_delete_page_endpoint_cleans_incremental_state(api_client):
    from apps.opspilot.models import BuildRecord, CheckItem, PageRelation

    kb = _kb()
    target = _page(kb, "Target")
    source = _page(kb, "Source", body="See [[Target]].")
    kb.refresh_from_db()
    old_generation_id = kb.active_generation_id
    build = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="success",
        stage="done",
        affected_pages=[source.id, target.id],
    )
    check = CheckItem.objects.create(
        knowledge_base=kb,
        check_type="conflict",
        status="open",
        related={"pages": [source.id, target.id]},
    )

    identity = _write_identity(kb)
    response = api_client.delete(
        f"/api/v1/opspilot/wiki_mgmt/page/{target.id}/?base_generation_id={identity['base_generation_id']}"
        f"&structure_version={identity['structure_version']}"
    )

    assert response.status_code == 200, response.content
    kb.refresh_from_db()
    target.refresh_from_db()
    assert target.status == "archived"
    assert kb.active_generation_id != old_generation_id
    assert not PageRelation.objects.filter(generation=kb.active_generation, from_page=source, to_page=target).exists()
    assert PageRelation.objects.filter(generation_id=old_generation_id, from_page=source, to_page=target).exists()
    assert BuildRecord.objects.filter(knowledge_base=kb, trigger="page_archive", status="success", affected_pages=[target.id]).exists()

    build.refresh_from_db()
    check.refresh_from_db()
    assert build.affected_pages == [source.id, target.id]
    assert check.related["pages"] == [source.id, target.id]


def _invalidate_sole_source(kb, page, wiki_factory):
    from apps.opspilot.models import PageEvidence
    from apps.opspilot.services.wiki.update_service import handle_material_deletion

    material = wiki_factory.ready_material(knowledge_base=kb)
    PageEvidence.objects.create(page=page, material=material, material_version=material.current_version)
    handle_material_deletion(material)


@pytest.mark.django_db
def test_page_list_can_filter_by_status(api_client, wiki_factory):
    kb = wiki_factory.bootstrapped_knowledge_base()
    active = _page(kb, "Active")
    invalid = _page(kb, "Invalid")
    _invalidate_sole_source(kb, invalid, wiki_factory)
    # 模拟兼容状态漂移，活动成员仍以该代快照为准。
    KnowledgePage.objects.filter(pk=active.pk).update(status="source_invalid")

    response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}&status=source_invalid")

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["count"] == 1
    assert [item["id"] for item in data["items"]] == [invalid.id]
    assert active.id not in [item["id"] for item in data["items"]]


@pytest.mark.django_db
def test_page_list_default_returns_active_only_and_explicit_filters_include_other_states(api_client, wiki_factory):
    from apps.opspilot.services.wiki.directory_service import archive_pages

    kb = wiki_factory.bootstrapped_knowledge_base()
    active = _page(kb, "Active")
    invalid = _page(kb, "Invalid")
    archived = _page(kb, "Archived")
    _invalidate_sole_source(kb, invalid, wiki_factory)
    kb.refresh_from_db()
    archive_pages(
        kb,
        page_ids=[archived.pk],
        base_generation_id=kb.active_generation_id,
        structure_version=kb.active_structure_revision.revision_no,
    )

    default_response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}")

    assert default_response.status_code == 200, default_response.content
    default_ids = [item["id"] for item in default_response.json()["data"]["items"]]
    assert active.id in default_ids
    assert invalid.id not in default_ids
    assert archived.id not in default_ids

    invalid_response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}&status=source_invalid")

    assert invalid_response.status_code == 200, invalid_response.content
    invalid_data = invalid_response.json()["data"]
    assert invalid_data["count"] == 1
    assert [item["id"] for item in invalid_data["items"]] == [invalid.id]

    archived_response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}&status=archived")

    assert archived_response.status_code == 200, archived_response.content
    archived_data = archived_response.json()["data"]
    assert archived_data["count"] == 1
    assert [item["id"] for item in archived_data["items"]] == [archived.id]


@pytest.mark.django_db
def test_archived_page_cannot_be_edited_or_version_restored(api_client):
    kb = _kb()
    page = _page(kb, "Archived", body="v1")
    page.status = "archived"
    page.save(update_fields=["status"])
    version_id = page.current_version_id

    update_response = api_client.put(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/",
        {"title": "Changed", "body": "v2"},
        format="json",
    )
    restore_response = api_client.post(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore/",
        {"version_id": version_id},
        format="json",
    )

    assert update_response.status_code == 400, update_response.content
    assert restore_response.status_code == 400, restore_response.content
    page.refresh_from_db()
    assert page.status == "archived"
    assert page.title == "Archived"
    assert page.current_version.body == "v1"


@pytest.mark.django_db
def test_archived_page_can_be_restored_to_active(api_client):
    kb = _kb()
    page = _page(kb, "Archived")
    _archive(page)
    page.refresh_from_db()
    assert page.status == "archived"

    response = api_client.post(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore_from_archive/", _write_identity(kb), format="json"
    )

    assert response.status_code == 200, response.content
    assert response.json()["data"]["page"]["status"] == "active"
    page.refresh_from_db()
    kb.refresh_from_db()
    assert page.status == "active"
    assert kb.active_generation.page_members.filter(page=page).exists()
    assert BuildRecord.objects.filter(knowledge_base=kb, trigger="page_restore_archive", status="success").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("operation", ["delete", "batch_delete", "restore_archive"])
def test_page_lifecycle_rejects_stale_generation(api_client, operation):
    kb = _kb()
    page = _page(kb, f"Stale generation {operation}")
    if operation == "restore_archive":
        _archive(page)
    stale_identity = _write_identity(kb)
    _page(kb, f"Next generation {operation}")
    current_identity = _write_identity(kb)
    page.refresh_from_db()
    original_status = page.status

    if operation == "delete":
        response = api_client.delete(
            f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/"
            f"?base_generation_id={stale_identity['base_generation_id']}&structure_version={stale_identity['structure_version']}"
        )

    elif operation == "batch_delete":
        response = api_client.post(
            "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
            {"knowledge_base": kb.id, "ids": [page.id], **stale_identity},
            format="json",
        )

    else:
        response = api_client.post(
            f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore_from_archive/", stale_identity, format="json"
        )

    assert response.status_code == 409, response.content
    page.refresh_from_db()
    assert page.status == original_status
    assert _write_identity(kb) == current_identity


@pytest.mark.django_db
def test_page_list_can_filter_by_title_and_type(api_client):
    kb = _kb()
    concept = _page(kb, "蓝鲸平台介绍", page_type="concept")
    entity = _page(kb, "蓝鲸平台组件", page_type="entity")
    other_entity = _page(kb, "作业平台", page_type="entity")

    response = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}&title=蓝鲸&page_type=entity")

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["count"] == 1
    assert [item["id"] for item in data["items"]] == [entity.id]
    assert concept.id not in [item["id"] for item in data["items"]]
    assert other_entity.id not in [item["id"] for item in data["items"]]


@pytest.mark.django_db
def test_batch_delete_pages_archives_current_kb_selection_in_new_generation(api_client):
    from apps.opspilot.models import BuildRecord, CheckItem, KnowledgePage, PageRelation

    kb = _kb()
    other_kb = _kb()
    source = _page(kb, "Source", body="See [[Invalid One]] and [[Invalid Two]].")
    invalid_one = _page(kb, "Invalid One")
    invalid_two = _page(kb, "Invalid Two")
    other_invalid = _page(other_kb, "Other Invalid")
    for page in [invalid_one, invalid_two, other_invalid]:
        page.status = "source_invalid"
        page.save(update_fields=["status"])
    kb.refresh_from_db()
    old_generation_id = kb.active_generation_id
    build = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_delete",
        status="success",
        stage="done",
        affected_pages=[source.id, invalid_one.id, invalid_two.id],
    )
    check = CheckItem.objects.create(
        knowledge_base=kb,
        check_type="source_invalid",
        status="auto_resolved",
        related={
            "pages": [invalid_one.id, invalid_two.id],
            "resolution": {"action": "automatic_maintenance", "operator": "system"},
        },
    )

    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
        {"knowledge_base": kb.id, "ids": [invalid_one.id, invalid_two.id], **_write_identity(kb)},
        format="json",
    )

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["deleted"] == 2
    assert data["changed"] == 2
    assert KnowledgePage.objects.filter(id__in=[invalid_one.id, invalid_two.id], status="archived").count() == 2
    assert KnowledgePage.objects.filter(id=other_invalid.id).exists()
    kb.refresh_from_db()
    assert not kb.active_generation.page_members.filter(page_id__in=[invalid_one.id, invalid_two.id]).exists()
    assert not PageRelation.objects.filter(generation=kb.active_generation, to_page_id__in=[invalid_one.id, invalid_two.id]).exists()
    assert PageRelation.objects.filter(generation_id=old_generation_id, to_page_id__in=[invalid_one.id, invalid_two.id]).exists()
    assert BuildRecord.objects.filter(knowledge_base=kb, trigger="page_archive", status="success").exists()

    build.refresh_from_db()
    check.refresh_from_db()
    assert build.affected_pages == [source.id, invalid_one.id, invalid_two.id]
    assert check.related["pages"] == [invalid_one.id, invalid_two.id]


@pytest.mark.django_db
def test_page_endpoint_retrieve_patch_diff_and_invalid_inputs(api_client):
    kb = _kb()
    page = _page(kb, "Page", body="v1")
    edit_page(page, body="v2", updated_by="tester")
    page.refresh_from_db()
    versions = list(page.page_versions.order_by("no"))

    retrieve = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/")
    invalid_page = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}&page=bad&page_size=bad")
    patch = api_client.patch(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/", {"title": "Renamed"}, format="json")
    valid_diff = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/diff/?from={versions[0].id}&to={versions[1].id}")
    missing_diff_params = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/diff/")
    missing_diff_version = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/diff/?from=999999&to=999998")
    missing_restore_version = api_client.post(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore/",
        {},
        format="json",
    )
    active_restore_archive = api_client.post(f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore_from_archive/")

    assert retrieve.status_code == 200, retrieve.content
    assert retrieve.json()["data"]["id"] == page.id
    assert invalid_page.status_code == 200, invalid_page.content
    assert patch.status_code == 200, patch.content
    assert patch.json()["data"]["title"] == "Renamed"
    assert valid_diff.status_code == 200, valid_diff.content
    assert valid_diff.json()["data"]["diff"]
    assert missing_diff_params.status_code == 400, missing_diff_params.content
    assert missing_diff_version.status_code == 404, missing_diff_version.content
    assert missing_restore_version.status_code == 400, missing_restore_version.content
    assert active_restore_archive.status_code == 400, active_restore_archive.content


@pytest.mark.django_db
def test_batch_delete_pages_validates_payload(api_client):
    kb = _kb()

    empty_ids = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
        {"knowledge_base": kb.id, "ids": []},
        format="json",
    )
    invalid_ids = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
        {"knowledge_base": kb.id, "ids": ["bad"]},
        format="json",
    )
    missing_kb = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
        {"ids": [1]},
        format="json",
    )
    not_found_kb = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/page/batch_delete/",
        {"knowledge_base": 999999, "ids": [1]},
        format="json",
    )

    assert empty_ids.status_code == 400, empty_ids.content
    assert invalid_ids.status_code == 400, invalid_ids.content
    assert missing_kb.status_code == 400, missing_kb.content
    assert not_found_kb.status_code == 400, not_found_kb.content


@pytest.mark.django_db
def test_build_record_endpoint_list_detail_retry_and_cancel(monkeypatch, api_client):
    kb = _kb()
    other_kb = _kb()
    material = Material.objects.create(
        knowledge_base=kb,
        name="source.md",
        material_type="text",
        text_content="body",
        status="building",
    )
    running = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="running",
        stage="generating",
        inputs={"material_id": material.id},
    )
    ghost_runner = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_queue",
        status="running",
        stage="running",
        inputs={"kind": "material_build_queue"},
    )
    BuildRecord.objects.create(knowledge_base=kb, trigger="rebuild", status="success", stage="done")
    BuildRecord.objects.create(knowledge_base=other_kb, trigger="material", status="running", stage="generating")
    delayed = []

    def fake_delay(*args):
        delayed.append(args)

    kicks = []
    monkeypatch.setattr("apps.opspilot.tasks.wiki_build_material_task.delay", fake_delay)
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_process_kb_material_builds_task.delay",
        lambda *args, **kwargs: kicks.append(args),
    )

    listed = api_client.get(f"/api/v1/opspilot/wiki_mgmt/build_record/?knowledge_base={kb.id}&status=running&trigger=material&page=bad&page_size=bad")
    detail = api_client.get(f"/api/v1/opspilot/wiki_mgmt/build_record/{running.id}/")
    retry_while_running = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{running.id}/retry/")
    cancel = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{running.id}/cancel/")

    assert listed.status_code == 200, listed.content
    data = listed.json()["data"]
    assert data["count"] == 1
    assert [item["id"] for item in data["items"]] == [running.id]
    assert detail.status_code == 200, detail.content
    assert detail.json()["data"]["id"] == running.id
    assert retry_while_running.status_code == 409, retry_while_running.content
    assert delayed == []
    assert cancel.status_code == 200, cancel.content
    running.refresh_from_db()
    material.refresh_from_db()
    ghost_runner.refresh_from_db()
    assert running.status == "cancelled"
    assert running.stage == "cancelled"
    assert material.status == "parse_failed"
    assert material.error_message == "构建已取消"
    assert ghost_runner.status == "failed"

    retry = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{running.id}/retry/")
    assert retry.status_code == 200, retry.content
    assert delayed == []
    material.refresh_from_db()
    assert material.status == "queued"
    assert kicks


@pytest.mark.django_db
def test_build_record_retry_ignores_hidden_queue_lease_after_cancel(monkeypatch, api_client):
    kb = _kb()
    material = Material.objects.create(
        knowledge_base=kb,
        name="stuck.pptx",
        material_type="text",
        text_content="body",
        status="building",
    )
    cancelled = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="cancelled",
        stage="cancelled",
        inputs={"material_id": material.id},
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_queue",
        status="running",
        stage="running",
        inputs={"kind": "material_build_queue"},
    )
    delayed = []
    kicks = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_build_material_task.delay",
        lambda *args: delayed.append(args),
    )
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_process_kb_material_builds_task.delay",
        lambda *args, **kwargs: kicks.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{cancelled.id}/retry/")

    assert response.status_code == 200, response.content
    assert delayed == []
    material.refresh_from_db()
    assert material.status == "queued"
    assert kicks


@pytest.mark.django_db
def test_build_record_retry_enqueues_behind_running_build(monkeypatch, api_client):
    kb = _kb()
    material = Material.objects.create(
        knowledge_base=kb,
        name="stuck.pptx",
        material_type="text",
        text_content="body",
        status="parse_failed",
    )
    cancelled = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="cancelled",
        stage="cancelled",
        inputs={"material_id": material.id},
    )
    sibling = Material.objects.create(
        knowledge_base=kb,
        name="queued.docx",
        material_type="text",
        text_content="body",
        status="queued",
    )
    other = Material.objects.create(
        knowledge_base=kb,
        name="live.md",
        material_type="text",
        text_content="body",
        status="building",
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="running",
        stage="generating",
        inputs={"material_id": other.id},
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_queue",
        status="running",
        stage="running",
        inputs={"kind": "material_build_queue"},
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_queue_item",
        status="running",
        stage="queued",
        inputs={"material_id": sibling.id},
    )
    delayed = []
    kicks = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_build_material_task.delay",
        lambda *args: delayed.append(args),
    )
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_process_kb_material_builds_task.delay",
        lambda *args, **kwargs: kicks.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{cancelled.id}/retry/")

    assert response.status_code == 200, response.content
    assert delayed == []
    assert kicks == []
    material.refresh_from_db()
    other.refresh_from_db()
    sibling.refresh_from_db()
    assert material.status == "queued"
    assert other.status == "building"
    assert sibling.status == "queued"
    payload = response.json()["data"]["queue"]
    assert payload["queued"] == [material.id]


@pytest.mark.django_db
def test_build_record_retry_rejects_when_rebuild_running(monkeypatch, api_client):
    kb = _kb()
    material = Material.objects.create(
        knowledge_base=kb,
        name="stuck.pptx",
        material_type="text",
        text_content="body",
        status="parse_failed",
    )
    cancelled = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="cancelled",
        stage="cancelled",
        inputs={"material_id": material.id},
    )
    BuildRecord.objects.create(knowledge_base=kb, trigger="rebuild", status="running", stage="generating")
    delayed = []
    kicks = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_build_material_task.delay",
        lambda *args: delayed.append(args),
    )
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_process_kb_material_builds_task.delay",
        lambda *args, **kwargs: kicks.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{cancelled.id}/retry/")

    assert response.status_code == 409, response.content
    assert response.json()["code"] == "knowledge_base_build_in_progress"
    material.refresh_from_db()
    assert material.status == "parse_failed"
    assert delayed == []
    assert kicks == []


@pytest.mark.django_db
def test_build_record_retry_rejects_when_material_update_running(monkeypatch, api_client):
    kb = _kb()
    material = Material.objects.create(
        knowledge_base=kb,
        name="stuck.pptx",
        material_type="text",
        text_content="body",
        status="parse_failed",
    )
    cancelled = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="cancelled",
        stage="cancelled",
        inputs={"material_id": material.id},
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_update",
        status="running",
        stage="generating",
        inputs={"material_id": material.id},
    )
    delayed = []
    kicks = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_build_material_task.delay",
        lambda *args: delayed.append(args),
    )
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_process_kb_material_builds_task.delay",
        lambda *args, **kwargs: kicks.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{cancelled.id}/retry/")

    assert response.status_code == 409, response.content
    assert response.json()["code"] == "knowledge_base_build_in_progress"
    material.refresh_from_db()
    assert material.status == "parse_failed"
    assert delayed == []
    assert kicks == []


@pytest.mark.django_db
def test_resume_builds_endpoint_is_removed(api_client):
    kb = _kb()
    response = api_client.post(
        "/api/v1/opspilot/wiki_mgmt/material/resume_builds/",
        {"knowledge_base": kb.id},
        format="json",
    )
    assert response.status_code in {404, 405}


@pytest.mark.django_db
def test_build_record_list_can_filter_by_maintenance_stage_failure(api_client):
    kb = _kb()
    chunk_failed = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        maintenance={
            "status": "partial",
            "stages": {
                "page_embedding": {"status": "success", "count": 1},
                "chunk_embedding": {"status": "failed", "error": "chunk provider down"},
            },
        },
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="partial",
        stage="done",
        maintenance={
            "status": "partial",
            "stages": {
                "page_embedding": {"status": "failed", "error": "page provider down"},
                "chunk_embedding": {"status": "success", "count": 3},
            },
        },
    )
    BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="success",
        stage="done",
        maintenance={
            "status": "success",
            "stages": {
                "page_embedding": {"status": "success", "count": 1},
                "chunk_embedding": {"status": "success", "count": 3},
            },
        },
    )

    response = api_client.get(
        f"/api/v1/opspilot/wiki_mgmt/build_record/?knowledge_base={kb.id}"
        "&maintenance_status=partial&maintenance_stage=chunk_embedding&maintenance_stage_status=failed"
    )

    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert data["count"] == 1
    assert [item["id"] for item in data["items"]] == [chunk_failed.id]


@pytest.mark.django_db
def test_build_record_retry_requires_existing_material(api_client):
    kb = _kb()
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material",
        status="failed",
        stage="failed",
        inputs={"material_id": 999999},
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry/")

    assert response.status_code == 400, response.content


@pytest.mark.django_db
def test_build_record_retry_dispatches_rebuild_with_original_record(monkeypatch, api_client):
    kb = _kb()
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="rebuild",
        status="failed",
        stage="failed",
        errors=["boom"],
    )
    delayed = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_rebuild_kb_task.delay",
        lambda *args: delayed.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry/")

    assert response.status_code == 200, response.content
    record.refresh_from_db()
    kb.refresh_from_db()
    identity = record.inputs["task_identity"]
    assert delayed == [(kb.id, None, "testuser", record.id, None, identity)]
    assert identity["source_fingerprints"] == []
    assert identity["base_generation_id"] == kb.active_generation_id
    assert record.status == "running"
    assert record.stage == "queued"
    assert record.errors == []


@pytest.mark.django_db
def test_build_record_retry_dispatches_material_update_task(monkeypatch, api_client, wiki_factory):
    kb = _kb()
    material = wiki_factory.ready_material(
        knowledge_base=kb,
        name="updated.md",
        material_type="text",
        text_content="new facts",
        status="updated",
    )
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="material_update",
        status="failed",
        stage="failed",
        inputs={"material_id": material.id},
    )
    delayed = []
    monkeypatch.setattr(
        "apps.opspilot.tasks.wiki_propose_update_task.delay",
        lambda *args: delayed.append(args),
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry/")

    assert response.status_code == 200, response.content
    assert len(delayed) == 1
    assert delayed[0][:4] == (material.id, None, "testuser", material.classification_root_id)
    assert delayed[0][4]["source_fingerprints"] == [
        {
            "material_id": material.id,
            "material_version_id": material.current_version_id,
            "content_hash": material.content_hash,
            "source_identity": material.source_identity,
        }
    ]
    material.refresh_from_db()
    assert material.status == "updated"  # 投递完成时，worker 尚未处理新版本。


@pytest.mark.django_db
def test_build_record_retry_rejects_incomplete_source_identity(api_client, monkeypatch):
    kb = _kb()
    material = Material.objects.create(knowledge_base=kb, name="pending.md", material_type="text", status="updated")
    record = BuildRecord.objects.create(knowledge_base=kb, trigger="material_update", status="failed", inputs={"material_id": material.pk})
    monkeypatch.setattr("apps.opspilot.tasks.wiki_propose_update_task.delay", lambda *args: pytest.fail("unexpected dispatch"))

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.pk}/retry/")

    assert response.status_code == 422
    assert response.json()["code"] == "source_identity_incomplete"


@pytest.mark.django_db
@pytest.mark.parametrize("worker_started", [False, True])
def test_rebuild_retry_dispatch_failure_only_compensates_queued_record(monkeypatch, api_client, worker_started):
    record = BuildRecord.objects.create(knowledge_base=_kb(), trigger="rebuild", status="failed", stage="failed")

    def fail_dispatch(*args):
        if worker_started:
            BuildRecord.objects.filter(pk=record.pk).update(stage="generating")
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr("apps.opspilot.tasks.wiki_rebuild_kb_task.delay", fail_dispatch)
    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.pk}/retry/")

    assert response.status_code == 503
    assert response.json()["code"] == "task_dispatch_failed"
    record.refresh_from_db()
    assert (record.status, record.stage) == (("running", "generating") if worker_started else ("failed", "failed"))


@pytest.mark.django_db
def test_decision_record_original_retry_requires_maintenance_endpoint(api_client):
    kb = _kb()
    record = BuildRecord.objects.create(
        knowledge_base=kb,
        trigger="decision",
        status="partial",
        stage="decision_applied",
    )

    response = api_client.post(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/retry/")

    assert response.status_code == 400, response.content
    assert "retry_maintenance" in response.json()["message"]


@pytest.mark.django_db
def test_page_archive_rolls_back_when_generation_publish_fails(
    monkeypatch,
    api_client,
):
    from apps.opspilot.services.wiki.directory_service import DirectoryServiceError

    kb = _kb()
    page = _page(kb, "Delete safely")
    identity = _write_identity(kb)

    monkeypatch.setattr(
        "apps.opspilot.services.wiki.directory_service.mark_generation_ready",
        lambda *args, **kwargs: (_ for _ in ()).throw(DirectoryServiceError("generation_unavailable", "generation unavailable")),
    )

    response = api_client.delete(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/"
        f"?base_generation_id={identity['base_generation_id']}&structure_version={identity['structure_version']}"
    )

    assert response.status_code == 422, response.content
    page.refresh_from_db()
    assert page.status == "active"
    assert _write_identity(kb) == identity
    assert kb.active_generation.page_members.filter(page=page).exists()
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="page_archive").exists()


@pytest.mark.django_db
def test_archive_restore_rolls_back_when_generation_publish_fails(monkeypatch, api_client):
    from apps.opspilot.services.wiki.directory_service import DirectoryServiceError

    kb = _kb()
    page = _page(kb, "Restore safely")
    _archive(page)
    identity = _write_identity(kb)
    monkeypatch.setattr(
        "apps.opspilot.services.wiki.directory_service.mark_generation_ready",
        lambda *args, **kwargs: (_ for _ in ()).throw(DirectoryServiceError("generation_unavailable", "generation unavailable")),
    )

    response = api_client.post(
        f"/api/v1/opspilot/wiki_mgmt/page/{page.id}/restore_from_archive/", identity, format="json"
    )

    assert response.status_code == 422, response.content
    page.refresh_from_db()
    assert page.status == "archived"
    assert _write_identity(kb) == identity
    assert not kb.active_generation.page_members.filter(page=page).exists()
    assert not BuildRecord.objects.filter(knowledge_base=kb, trigger="page_restore_archive").exists()
