import json

import pytest

_FAKE_PAGES = [
    {"page_type": "concept", "title": "重启服务", "tags": ["ops"], "body": "用 systemctl restart 重启。"},
    {"page_type": "qa", "title": "如何重启", "tags": [], "body": "问:如何重启?答:systemctl restart。"},
]


def _material(kb, **overrides):
    from apps.opspilot.tests.wiki.factories import WikiFactory

    return WikiFactory().ready_material(knowledge_base=kb, **overrides)


def _page(kb, **overrides):
    from apps.opspilot.tests.wiki.factories import WikiFactory

    return WikiFactory().page(knowledge_base=kb, **overrides)


from apps.opspilot.services.wiki.build_service import MaterialPageGeneration
from apps.opspilot.services.wiki.conflict_candidate_routing_service import ConflictRoutingResult


def _generation(pages=None):
    return MaterialPageGeneration(pages=list(pages if pages is not None else _FAKE_PAGES), skipped=[])


def _counts(**overrides):
    values = {"new": 0, "updated": 0, "restored": 0, "unchanged": 0, "pending_review": 0}
    values.update(overrides)
    return values


def _stub_conflict_routing(monkeypatch, comparisons=None):
    resolved = {} if comparisons is None else comparisons

    def fake_route(candidate_generation_id, pages_data, **kwargs):
        mapped = resolved(pages_data) if callable(resolved) else resolved
        return ConflictRoutingResult(
            comparisons=mapped,
            compact_candidate_count=len(mapped),
            evidence_page_ids=(),
            old_evidence_tokens=0,
            overflow_count=0,
            llm_called=False,
            unresolved_incoming_indexes=(),
        )

    monkeypatch.setattr(
        "apps.opspilot.services.wiki.generation_material_build_service.route_material_conflicts",
        fake_route,
    )


def _stub_generated_pages(monkeypatch, build_service, pages_for_text=_FAKE_PAGES):
    def fake_generate(kb, source_text, llm_model_id, **kwargs):
        if callable(pages_for_text):
            return pages_for_text(kb, source_text, llm_model_id)
        return pages_for_text

    monkeypatch.setattr(build_service, "_llm_extract_facts", lambda text, llm_model_id: text)
    monkeypatch.setattr(build_service, "_llm_generate_pages", fake_generate)
    monkeypatch.setattr(
        "apps.opspilot.services.wiki.generation_material_build_service.generate_material_pages_with_budget",
        lambda kb, text, llm_model_id, **kwargs: _generation(fake_generate(kb, text, llm_model_id)),
    )
    _stub_conflict_routing(monkeypatch)
    monkeypatch.setattr(
        "apps.opspilot.services.wiki.generation_publication_service.enrich_generation_colloquial_aliases_safely",
        lambda *args, **kwargs: {"status": "skipped", "updated": 0, "llm_called": False},
    )
    monkeypatch.setattr(
        "apps.opspilot.services.wiki.generation_navigation_service.enhance_generation_overviews",
        lambda *args, **kwargs: {"status": "skipped", "updated": 0, "llm_called": False},
    )


def _patch_parsed_markdown(monkeypatch, text):
    monkeypatch.setattr(
        "apps.opspilot.services.wiki.generation_material_build_service.load_parsed_markdown",
        lambda material: text,
    )


@pytest.mark.django_db
def test_build_from_material_creates_pages_versions_evidence(monkeypatch):
    from apps.opspilot.models import KnowledgePage, Material, PageEvidence, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="t", ai_summary="重启服务摘要")
    _stub_generated_pages(monkeypatch, build_service)
    record = build_service.build_from_material(material, llm_model_id=1)

    assert record.status == "success"
    assert record.counts["new"] == 2
    assert KnowledgePage.objects.filter(knowledge_base=kb).count() == 2
    page = KnowledgePage.objects.get(title="重启服务")
    assert page.current_version is not None
    assert PageVersion.objects.filter(page=page, is_current=True).count() == 1
    assert PageEvidence.objects.filter(page=page, material=material).count() == 1


@pytest.mark.django_db
def test_build_from_material_records_source_chunk_locator_for_new_page(monkeypatch):
    from apps.opspilot.models import Material, PageEvidence, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="raw")
    tail_marker = "TAIL_COMPONENT_NEEDS_PAGE"
    parsed_markdown = ("head content\n" * 1200) + f"\n{tail_marker} 是尾部组件的关键事实。"

    _patch_parsed_markdown(monkeypatch, parsed_markdown)
    _stub_generated_pages(
        monkeypatch,
        build_service,
        [{"page_type": "entity", "title": "尾部组件", "tags": [], "body": f"{tail_marker} 负责尾部能力。"}],
    )

    build_service.build_from_material(material, llm_model_id=1)

    evidence = PageEvidence.objects.get(material=material)
    locator = json.loads(evidence.locator)
    assert locator["kind"] == "material_chunk"
    assert locator["chunk_index"] > 0
    assert locator["chunk_count"] > 1
    assert locator["start"] < locator["end"]
    assert tail_marker in locator["snippet"]


@pytest.mark.django_db
def test_build_from_material_updates_existing_evidence_locator_when_source_chunk_changes(monkeypatch):
    from apps.opspilot.models import Material, PageEvidence, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="raw")
    first_text = "HEAD_MARKER 是头部事实。"
    second_text = ("head filler\n" * 1200) + "\nTAIL_MARKER 是尾部事实。"
    generated_pages = [
        {"page_type": "entity", "title": "平台组件", "tags": [], "body": "HEAD_MARKER 是头部事实。"},
        {"page_type": "entity", "title": "平台组件", "tags": [], "body": "TAIL_MARKER 是尾部事实。"},
    ]

    _stub_generated_pages(
        monkeypatch,
        build_service,
        lambda kb, source_text, llm_model_id: [generated_pages.pop(0)],
    )
    _patch_parsed_markdown(monkeypatch, first_text)
    build_service.build_from_material(material, llm_model_id=1)

    evidence = PageEvidence.objects.get(material=material)
    first_locator = json.loads(evidence.locator)
    assert "HEAD_MARKER" in first_locator["snippet"]

    _patch_parsed_markdown(monkeypatch, second_text)
    build_service.build_from_material(material, llm_model_id=1)

    evidence.refresh_from_db()
    second_locator = json.loads(evidence.locator)
    assert second_locator["chunk_index"] > 0
    assert "TAIL_MARKER" in second_locator["snippet"]


@pytest.mark.django_db
def test_build_record_inputs_include_source_trace(monkeypatch):
    from apps.opspilot.models import Material, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="平台资料", text_content="raw")
    marker = "TRACE_MARKER_COMPONENT"
    parsed_markdown = ("head content\n" * 1200) + f"\n{marker} 属于尾部片段。"

    _patch_parsed_markdown(monkeypatch, parsed_markdown)
    _stub_generated_pages(
        monkeypatch,
        build_service,
        [{"page_type": "entity", "title": "尾部组件", "tags": [], "body": f"{marker} 正文"}],
    )

    record = build_service.build_from_material(material, llm_model_id=1)

    source_trace = record.inputs["source_trace"]
    assert record.inputs["material_name"] == "平台资料"
    assert len(source_trace["chunks"]) > 1
    assert source_trace["chunks"][-1]["index"] > 0
    assert marker in source_trace["chunks"][-1]["preview"]
    page_action = source_trace["page_actions"][0]
    assert page_action["title"] == "尾部组件"
    assert page_action["action"] == "create"
    assert page_action["source_locator"]["chunk_index"] == source_trace["chunks"][-1]["index"]


@pytest.mark.django_db
def test_rebuilding_material_after_logical_archive_reuses_existing_page_identity(api_client, monkeypatch):
    from apps.opspilot.models import KnowledgePage, Material, PageEvidence, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.viewsets import wiki_page_view

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="t")
    _stub_generated_pages(monkeypatch, build_service)
    first_record = build_service.build_from_material(material, llm_model_id=1)

    monkeypatch.setattr(
        wiki_page_view,
        "cascade",
        lambda knowledge_base, page_ids, event, **kwargs: {
            "status": "success",
            "event": event,
            "affected_page_ids": list(page_ids),
            "stages": {},
        },
    )

    kb.refresh_from_db()
    deleted_page = KnowledgePage.objects.get(knowledge_base=kb, title="重启服务")
    deleted_page_id = deleted_page.id
    kept_page = KnowledgePage.objects.get(knowledge_base=kb, title="如何重启")
    kept_page_id = kept_page.id
    response = api_client.delete(
        f"/api/v1/opspilot/wiki_mgmt/page/{deleted_page.id}/"
        f"?base_generation_id={kb.active_generation_id}&structure_version={kb.active_structure_revision.revision_no}"
    )
    assert response.status_code == 200, response.content
    deleted_page.refresh_from_db()
    assert deleted_page.status == "archived"

    second_record = build_service.build_from_material(material, llm_model_id=1)

    assert first_record.counts["new"] == 2
    assert second_record.counts == _counts(restored=1, updated=1)
    assert KnowledgePage.objects.get(knowledge_base=kb, title="重启服务").id == deleted_page_id
    assert KnowledgePage.objects.filter(knowledge_base=kb, title="如何重启").count() == 1
    assert KnowledgePage.objects.get(knowledge_base=kb, title="如何重启").id == kept_page_id
    assert PageVersion.objects.filter(page_id=kept_page_id).count() == 2
    assert PageEvidence.objects.filter(page_id=kept_page_id, material=material).count() == 1


@pytest.mark.django_db
def test_same_title_from_different_materials_preserves_existing_body_and_sources(monkeypatch):
    from apps.opspilot.models import KnowledgePage, Material, PageEvidence, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    first_material = _material(kb, name="first", text_content="first")
    second_material = _material(kb, name="second", text_content="second")

    _stub_generated_pages(
        monkeypatch,
        build_service,
        [{"page_type": "entity", "title": "蓝鲸平台", "tags": ["first"], "body": "第一份资料正文"}],
    )
    first_record = build_service.build_from_material(first_material, llm_model_id=1)

    _stub_generated_pages(
        monkeypatch,
        build_service,
        [{"page_type": "entity", "title": "蓝鲸平台", "tags": ["second"], "body": "第二份资料正文"}],
    )
    second_record = build_service.build_from_material(second_material, llm_model_id=1)

    page = KnowledgePage.objects.get(knowledge_base=kb, title="蓝鲸平台")
    body = page.current_version.body
    assert first_record.counts["new"] == 1
    assert second_record.counts == _counts(updated=1)
    assert "第一份资料正文" in body
    assert "第二份资料正文" in body
    assert PageEvidence.objects.filter(page=page).count() == 2


@pytest.mark.django_db
def test_llm_generate_pages_exposes_existing_page_catalog_and_preserves_match_id(monkeypatch):
    from apps.opspilot.models import KnowledgePage, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb-catalog", team=[1], purpose_md="# P", schema_md="# S")
    existing = KnowledgePage.objects.create(
        knowledge_base=kb,
        page_type="concept",
        title="出差报销流程",
        contribution="ai",
    )

    def fake_invoke(llm_model_id, prompt):
        assert "existing_page_id" in prompt
        assert str(existing.id) in prompt
        assert existing.title in prompt
        return json.dumps(
            {
                "pages": [
                    {
                        "page_type": "concept",
                        "title": "差旅报销",
                        "tags": ["报销"],
                        "body": "超过 5000 元由 Leader B 终审。",
                        "existing_page_id": existing.id,
                    }
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(build_service, "_invoke_llm", fake_invoke)

    pages = build_service._llm_generate_pages(kb, "报销规则", llm_model_id=1)

    assert pages[0]["existing_page_id"] == existing.id


@pytest.mark.django_db
def test_build_ai_conflict_for_drifted_title_creates_review_candidate(monkeypatch):
    from apps.opspilot.models import CheckItem, KnowledgePage, PageEvidence, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb-ai-conflict", team=[1], purpose_md="# P", schema_md="# S")
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, _version_b = _decision_material(kb, "B", "hash-b")
    page = _page(
        kb,
        page_type="concept",
        title="出差报销流程",
        body="超过 5000 元由 Leader A 终审。",
        contribution="ai",
        update_method="ai_create",
    )
    PageEvidence.objects.create(page=page, material=material_a, material_version=version_a)

    _stub_generated_pages(
        monkeypatch,
        build_service,
        [
            {
                "page_type": "concept",
                "title": "差旅报销",
                "tags": ["报销"],
                "body": "超过 5000 元由 Leader B 终审。",
                "existing_page_id": page.id,
            }
        ],
    )
    _stub_conflict_routing(
        monkeypatch,
        {
            0: {
                "old_page_id": page.id,
                "same_subject": True,
                "relation": "conflict",
                "reason": "同一金额区间的最终审批人不一致",
            }
        },
    )

    record = build_service.build_from_material(material_b, llm_model_id=1, operator="admin")

    assert record.counts == _counts(pending_review=1)
    assert KnowledgePage.objects.filter(knowledge_base=kb).count() == 1
    check = CheckItem.objects.get(knowledge_base=kb, status="open")
    assert check.related == {"pages": [page.id], "materials": [material_b.id]}
    page.refresh_from_db()
    assert page.current_version.body == "超过 5000 元由 Leader A 终审。"


@pytest.mark.django_db
def test_build_from_material_creates_review_candidate_for_human_page(monkeypatch):
    from apps.opspilot.models import CheckItem, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S")
    material = _material(kb, name="m", text_content="蓝鲸平台资料")
    page = _page(
        kb,
        page_type="entity",
        title="蓝鲸平台",
        body="人工正文",
        contribution="human",
    )

    _stub_generated_pages(
        monkeypatch,
        build_service,
        [{"page_type": "entity", "title": "蓝鲸平台", "tags": [], "body": "AI 正文"}],
    )

    record = build_service.build_from_material(material, llm_model_id=1, operator="admin")

    assert record.counts == _counts(pending_review=1)
    assert record.affected_pages == [page.id]
    check = CheckItem.objects.get(knowledge_base=kb, check_type="cannot_merge")
    assert check.related == {"pages": [page.id], "materials": [material.id]}
    page.refresh_from_db()
    assert page.current_version.body == "人工正文"


@pytest.mark.django_db
def test_merge_ai_page_updates_metadata_status_and_evidence_version():
    from apps.opspilot.models import BuildRecord, KnowledgePage, Material, MaterialVersion, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S")
    material = Material.objects.create(knowledge_base=kb, name="m", material_type="text", text_content="平台资料")
    material_version = MaterialVersion.objects.create(material=material, content_locator="old.md", content_hash="old")
    material.current_version = material_version
    material.save(update_fields=["current_version"])
    page = KnowledgePage.objects.create(
        knowledge_base=kb,
        page_type="concept",
        title="旧标题",
        tags=["old"],
        contribution="ai",
        status="source_invalid",
    )
    page_version = PageVersion.objects.create(page=page, no=1, body="", change_type="ai_create", is_current=True)
    page.current_version = page_version
    page.save(update_fields=["current_version"])
    build = BuildRecord.objects.create(knowledge_base=kb, trigger="material", status="running")

    action = build_service._merge_ai_page(
        page,
        material,
        build,
        {"page_type": "entity", "title": "新标题", "tags": ["new"], "body": "新正文"},
        locator="chunk-1",
    )

    page.refresh_from_db()
    assert action == "updated"
    assert page.page_type == "entity"
    assert page.title == "新标题"
    assert page.status == "active"
    assert page.tags == ["old", "new"]
    assert page.current_version.body == "新正文"
    evidence = page.evidences.get(material=material)
    assert evidence.material_version == material_version
    assert evidence.locator == "chunk-1"


def test_parse_pages_returns_empty_for_malformed_json():
    from apps.opspilot.services.wiki import build_service

    assert build_service._parse_pages('{"pages": [bad json]}') == []


def test_parse_pages_handles_code_fence_and_missing_json_object():
    from apps.opspilot.services.wiki import build_service

    fenced = '```json\n{"pages":[{"page_type":"concept","title":"蓝鲸平台","body":"body"}]}\n```'

    assert build_service._parse_pages(fenced)[0]["title"] == "蓝鲸平台"
    assert build_service._parse_pages("no json here") == []


def test_parse_pages_tolerates_deepseek_style_wrappers():
    from apps.opspilot.services.wiki import build_service

    with_think = "<think>先规划再输出</think>\n" "下面是结果：\n" '```json\n{"pages":[{"page_type":"concept","title":"配置平台","body":"定义"}]}\n```'
    assert build_service._parse_pages(with_think)[0]["title"] == "配置平台"

    fullwidth = '｛"pages":［｛"page_type":"entity","title":"作业平台","body":"能力"｝］｝'
    assert build_service._parse_pages(fullwidth)[0]["title"] == "作业平台"

    bare_array = '[{"page_type":"concept","title":"节点管理","body":"说明"}]'
    assert build_service._parse_pages(bare_array)[0]["title"] == "节点管理"

    noisy_fences = "```\nnot json\n```\n" '最终 JSON：\n```json\n{"pages":[{"page_type":"concept","title":"监控","body":"指标"}]}\n```'
    assert build_service._parse_pages(noisy_fences)[0]["title"] == "监控"


def test_bounded_generation_prompt_includes_json_only_rules():
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    prompt = build_service._bounded_generation_prompt(
        SimpleNamespace(introduction="目的"),
        "资料正文",
        structure_revision=SimpleNamespace(structure_snapshot={"page_types": ["concept"], "directories": []}),
        classification_root_id=None,
        source_metadata={"source_title": "资料A"},
    )
    assert "第一个非空白字符必须是 {" in prompt
    assert "不要用 ``` 代码块包裹" in prompt
    assert "Fixed Structure Schema" in prompt
    assert "资料正文" in prompt
    assert "# Introduction\n目的" in prompt
    assert "purpose_md" not in prompt


def test_wiki_llm_invocation_uses_wiki_timeout(monkeypatch):
    from apps.opspilot.services.wiki import build_service

    class FakeModel:
        openai_api_base = "https://api.openai.com"
        openai_api_key = "sk-key"
        model_name = "wiki-model"
        protocol_type = "openai"
        vendor_id = None

    captured = {}

    monkeypatch.setenv("WIKI_LLM_INVOKE_TIMEOUT", "240")
    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: FakeModel())

    def fake_invoke(request, messages):
        captured["request"] = request
        return "ok"

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fake_invoke)

    assert build_service._invoke_llm(1, "prompt") == "ok"
    assert captured["request"].extra_config["timeout"] == 240.0
    assert captured["request"].protocol_type == "openai"
    assert captured["request"].temperature == 0.0
    assert "response_format" not in (captured["request"].extra_config or {})

    assert build_service._invoke_llm(1, "prompt", force_json=True) == "ok"
    assert captured["request"].extra_config["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    "model_name,expected",
    [
        ("wiki-model", 0.0),
        ("gpt-4o", 0.0),
        ("qwen-plus", 0.0),
        ("o10", 0.0),
        ("gpt-5", None),
        ("gpt-5.1", None),
        ("gpt-5-mini", None),
        ("openai/gpt-5-nano", None),
        ("o1", None),
        ("o1-mini", None),
        ("o3", None),
        ("o3-mini", None),
        ("o4-mini", None),
        ("kimi-for-coding", None),
        ("moonshot/kimi-for-coding", None),
        ("kimi-k2", None),
        ("kimi-for-coding-highspeed", None),
        ("k3", None),
        ("k3-256k", None),
        ("moonshot-v1-128k", None),
    ],
)
def test_wiki_llm_temperature_by_model(model_name, expected):
    from apps.opspilot.services.wiki import build_service

    assert build_service._wiki_llm_temperature(model_name) == expected


def test_wiki_llm_invocation_omits_temperature_for_gpt5(monkeypatch):
    from apps.opspilot.services.wiki import build_service

    class FakeModel:
        openai_api_base = "https://api.openai.com"
        openai_api_key = "sk-key"
        model_name = "gpt-5-mini"
        protocol_type = "openai"
        vendor_id = None

    captured = {}

    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: FakeModel())

    def fake_invoke(request, messages):
        captured["request"] = request
        return "ok"

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fake_invoke)

    assert build_service._invoke_llm(1, "prompt") == "ok"
    assert captured["request"].temperature is None


def test_finalize_coerces_missing_page_type_and_promotes_source_only_output():
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    kb = SimpleNamespace(id=1)
    structure_revision = SimpleNamespace(structure_snapshot={"page_types": ["source", "concept"], "directories": []})

    coerced = build_service._finalize_material_pages(
        [
            {"title": "配置平台", "body": "配置平台负责资源模型与实例管理。"},
            {
                "page_type": "source",
                "title": "资料A",
                "body": "本资料介绍配置平台与作业平台的职责边界。",
            },
        ],
        kb=kb,
        structure_revision=structure_revision,
        source_metadata={"source_title": "资料A", "display_name": "资料A"},
    )
    assert any(page["page_type"] == "concept" and page["title"] == "配置平台" for page in coerced)
    assert all(page["page_type"] != "source" for page in coerced)

    promoted = build_service._finalize_material_pages(
        [
            {
                "page_type": "source",
                "title": "资料A",
                "body": "这是足够长的来源正文，用于在缺少主题页时提升为概念页，避免整次构建失败。",
            }
        ],
        kb=kb,
        structure_revision=structure_revision,
        source_metadata={"source_title": "资料A", "display_name": "资料A"},
    )
    assert any(page["page_type"] == "concept" for page in promoted)
    assert all(page["page_type"] != "source" for page in promoted)


def test_generation_page_contract_includes_fact_preservation_rules():
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    structure_revision = SimpleNamespace(structure_snapshot={"page_types": ["source", "concept", "entity"], "directories": []})
    contract = build_service._generation_page_contract(
        structure_revision,
        source_metadata={"source_title": "资料A", "display_name": "资料A"},
    )
    assert "可核验事实保留硬性要求" in contract
    assert "联系人姓名、电话、内线/分机" in contract
    assert "禁止把资料中已写明的具体事实改写成" in contract
    assert "仅当资料确实未给出时才写信息缺口" in contract


def test_ensure_contact_facts_preserved_backfills_missing_contacts():
    from apps.opspilot.services.wiki import build_service

    source_text = "后备电源安全管理指引\n" "联系人：丁妍曼  联系电话：0757-23623013  内线：3013\n" "联系人：何永根  联系电话：0757-27720410  内线：1410\n"
    pages = [
        {
            "page_type": "concept",
            "title": "日常巡检",
            "body": "应定期检查电池与线路状态。",
        },
        {
            "page_type": "concept",
            "title": "后备电源安全管理指引",
            "body": "联系方式是否仍有效未确认。",
        },
        {
            "page_type": "source",
            "title": "资料：后备电源",
            "body": "本资料介绍后备电源安全管理要求。",
        },
    ]

    result = build_service.ensure_contact_facts_preserved(source_text, pages)
    target = next(page for page in result if "指引" in page["title"])
    body = target["body"]
    assert "## 联系方式" in body
    assert "丁妍曼" in body
    assert "0757-23623013" in body
    assert "3013" in body
    assert "何永根" in body
    assert "0757-27720410" in body
    assert "1410" in body

    source = next(page for page in result if page["page_type"] == "source")
    assert "丁妍曼" in source["body"]
    assert "0757-23623013" in source["body"]
    assert "3013" in source["body"]
    # 联系方式应靠前，避免页末被检索摘录截断
    assert source["body"].find("## 联系方式") < source["body"].find("本资料介绍")

    again = build_service.ensure_contact_facts_preserved(source_text, result)
    assert again[1]["body"].count("丁妍曼") == body.count("丁妍曼")
    assert again[1]["body"].count("## 联系方式") == 1


def test_prepare_page_data_with_contact_facts_covers_source_only_publish_path():
    """主题页进待审批时，唯一生效的 source 页仍必须带上联系方式。"""
    from apps.opspilot.services.wiki import build_service

    source_text = "联系人：丁妍曼  联系电话：0757-23623013  内线：3013\n" "联系人：何永根  联系电话：0757-27720410  内线：1410\n"
    # 模拟定稿时联系方式只写进了主题页；source 仅有摘要。
    source_page = {
        "page_type": "source",
        "title": "资料：后备电源安全管理指引",
        "body": "资料包含联系人信息，但未写出具体电话。\n\n## 已知缺口\n- 联系方式是否仍有效未确认。",
    }
    prepared = build_service.prepare_page_data_with_contact_facts(source_text, source_page)
    assert "丁妍曼" in prepared["body"]
    assert "何永根" in prepared["body"]
    assert "0757-23623013" in prepared["body"]
    assert "0757-27720410" in prepared["body"]
    assert "3013" in prepared["body"]
    assert "1410" in prepared["body"]
    # 靠前插入，避免问答摘录截断页末
    assert prepared["body"].find("## 联系方式") < prepared["body"].find("已知缺口")
    assert build_service.published_pages_missing_contact_facts(source_text, [prepared]) == []


def test_finalize_material_pages_backfills_contacts_from_source_text():
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    kb = SimpleNamespace(id=1)
    structure_revision = SimpleNamespace(structure_snapshot={"page_types": ["source", "concept"], "directories": []})
    source_text = "联系人：丁妍曼\n电话：0757-23623013\n内线：3013\n"
    pages = build_service._finalize_material_pages(
        [
            {
                "page_type": "concept",
                "title": "安全管理指引",
                "body": "信息缺口：联系方式是否仍有效未确认。",
            },
            {
                "page_type": "source",
                "title": "资料A",
                "body": "本资料介绍安全管理要求。",
            },
        ],
        kb=kb,
        structure_revision=structure_revision,
        source_metadata={"source_title": "资料A", "display_name": "资料A"},
        source_text=source_text,
    )
    joined = "\n".join(page["body"] for page in pages)
    assert "丁妍曼" in joined
    assert "0757-23623013" in joined
    assert "3013" in joined


def test_generate_and_finalize_pages_retries_once_on_empty_topic_pages(monkeypatch):
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    calls = []

    def fake_invoke(_model_id, prompt, *, budget=None, stage="wiki_llm", output_reserve=1500, force_json=False):
        calls.append({"stage": stage, "force_json": force_json, "prompt": prompt})
        if stage == "material_generate":
            return '{"pages":[{"page_type":"source","title":"资料A","body":"仅来源"}]}'
        return '{"pages":[' '{"page_type":"source","title":"资料A","body":"来源页"},' '{"page_type":"concept","title":"主题A","body":"主题正文"}' "]}"

    monkeypatch.setattr(build_service, "_invoke_llm", fake_invoke)
    kb = SimpleNamespace(introduction="")
    structure_revision = SimpleNamespace(
        structure_snapshot={
            "page_types": ["source", "concept"],
            "directories": [],
        }
    )
    pages = build_service._generate_and_finalize_pages(
        llm_model_id=1,
        prompt="base prompt",
        budget=None,
        stage="material_generate",
        output_reserve=1000,
        kb=kb,
        structure_revision=structure_revision,
        source_metadata={"source_title": "资料A", "display_name": "资料A"},
    )

    assert [item["stage"] for item in calls] == ["material_generate", "material_generate_retry_2"]
    assert all(item["force_json"] for item in calls)
    assert "Previous output rejected" in calls[1]["prompt"]
    assert {page["page_type"] for page in pages} == {"concept"}
    assert all(page["page_type"] != "source" for page in pages)


def test_isolated_openai_falls_back_when_response_format_unsupported(monkeypatch):
    from types import SimpleNamespace

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.metis.llm.common import llm_client_factory as factory

    class FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if "response_format" in kwargs:
                raise RuntimeError("Unsupported parameter: 'response_format'")
            return SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=1, completion_tokens=2),
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content='{"pages":[]}', refusal=None),
                    )
                ],
            )

    class FakeClient:
        def __init__(self):
            self.chat = SimpleNamespace(completions=FakeCompletions())

    fake_client = FakeClient()
    monkeypatch.setattr(factory.LLMClientFactory, "_create_isolated_openai_client", lambda request: fake_client)

    request = BasicLLMRequest(
        openai_api_base="https://api.openai.com",
        openai_api_key="sk",
        model="deepseek-chat",
        temperature=0,
        user_message="hi",
        max_output_tokens=100,
        protocol_type="openai",
        extra_config={"response_format": {"type": "json_object"}},
    )
    text = factory.LLMClientFactory._invoke_isolated_openai(
        request,
        [{"role": "user", "content": "hi"}],
    )

    assert text == '{"pages":[]}'
    assert len(fake_client.chat.completions.calls) == 2
    assert "response_format" in fake_client.chat.completions.calls[0]
    assert "response_format" not in fake_client.chat.completions.calls[1]


def test_wiki_llm_invocation_falls_back_on_invalid_timeout_and_errors(monkeypatch):
    from apps.opspilot.services.wiki import build_service

    monkeypatch.setenv("WIKI_LLM_INVOKE_TIMEOUT", "invalid")

    assert build_service._wiki_llm_timeout() == build_service._WIKI_LLM_TIMEOUT_SECONDS
    assert build_service._invoke_llm(None, "prompt") == ""

    def raise_model_error(id):
        raise RuntimeError("boom")

    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", raise_model_error)

    assert build_service._invoke_llm(1, "prompt") == ""


def test_budgeted_wiki_llm_raises_on_empty_output(monkeypatch):
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.wiki_budget_service import LLMCallBudget

    class FakeModel:
        openai_api_base = "https://api.openai.com"
        openai_api_key = "sk-key"
        model_name = "wiki-model"
        protocol_type = "openai"
        vendor_id = None

    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: FakeModel())

    def fake_invoke(request, messages):
        request.extra_config = {
            **(request.extra_config or {}),
            "_isolated_finish_reason": "stop",
            "_isolated_usage": {"prompt_tokens": 12, "completion_tokens": 0},
        }
        return ""

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fake_invoke)
    budget = LLMCallBudget(max_calls=2, max_total_tokens=60000, scope="wiki_material:empty")

    with pytest.raises(build_service.BuildOutputInvalid) as exc:
        build_service._invoke_llm(
            1,
            "prompt",
            budget=budget,
            stage="material_generate",
            output_reserve=6000,
        )

    assert "build_output_empty_llm" in str(exc.value)
    assert "material_generate" in str(exc.value)


def test_wiki_llm_invoke_logs_thinking_flags_without_payload(monkeypatch, caplog):
    import logging

    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.wiki_budget_service import LLMCallBudget

    secret = "sk-wiki-llm-PROMPT-SENTINEL"

    class FakeModel:
        openai_api_base = "https://api.openai.com"
        openai_api_key = secret
        model_name = "qwen3.8-27b"
        protocol_type = "openai"
        vendor_id = None

    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: FakeModel())

    def fake_invoke(request, messages):
        request.extra_config = {
            **(request.extra_config or {}),
            "_isolated_finish_reason": "length",
            "_isolated_output_truncated": True,
            "_isolated_thinking_enable": False,
            "_isolated_thinking_template_enable": False,
            "_isolated_has_reasoning_content": True,
            "_isolated_content_chars": 0,
            "_isolated_usage": {
                "prompt_tokens": 3849,
                "completion_tokens": 2000,
                "reasoning_tokens": 1990,
            },
        }
        return ""

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fake_invoke)
    caplog.set_level(logging.INFO, logger="opspilot")
    budget = LLMCallBudget(max_calls=2, max_total_tokens=60000, scope="wiki_material:log")

    with pytest.raises(build_service.BuildOutputInvalid) as exc:
        build_service._invoke_llm(
            1,
            secret,
            budget=budget,
            stage="material_conflict_batch",
            output_reserve=2000,
        )

    records = [record for record in caplog.records if str(record.msg).startswith("wiki_llm_invoke ")]
    assert len(records) == 1
    record = records[0]
    assert record.msg == (
        "wiki_llm_invoke stage=%s model=%s max_output=%s finish_reason=%s truncated=%s "
        "content_chars=%s prompt_tokens=%s completion_tokens=%s reasoning_tokens=%s "
        "has_reasoning=%s thinking_enable=%s thinking_template_enable=%s"
    )
    assert record.args == (
        "material_conflict_batch",
        "qwen3.8-27b",
        2000,
        "length",
        "true",
        0,
        3849,
        2000,
        1990,
        "true",
        "false",
        "false",
    )
    rendered = record.getMessage()
    assert secret not in rendered
    assert secret not in "".join(str(part) for part in record.args)
    assert "build_output_empty_llm" in str(exc.value)
    assert "material_conflict_batch" in str(exc.value)


def test_budgeted_wiki_llm_raises_on_provider_error(monkeypatch, caplog):
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.wiki_budget_service import LLMCallBudget

    class FakeModel:
        openai_api_base = "https://api.openai.com"
        openai_api_key = "sk-key"
        model_name = "wiki-model"
        protocol_type = "openai"
        vendor_id = None

    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *args: build_service.LLMModel.objects)
    monkeypatch.setattr(build_service.LLMModel.objects, "get", lambda id: FakeModel())
    provider_error = RuntimeError("provider down: provider-secret-sentinel")

    def fail(*args, **kwargs):
        raise provider_error

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", fail)
    budget = LLMCallBudget(max_calls=2, max_total_tokens=60000, scope="wiki_material:error")

    with pytest.raises(build_service.BuildOutputInvalid) as exc:
        build_service._invoke_llm(1, "prompt", budget=budget, stage="material_generate")

    assert "build_output_llm_error" in str(exc.value)
    assert "provider down" in str(exc.value)
    assert exc.value.__cause__ is provider_error
    assert budget.used_calls == 1
    traces = [record for record in caplog.records if record.exc_info]
    assert len(traces) == 1
    assert traces[0].msg == "wiki_build_llm_failed model_id=%s failed_stage=%s error_type=%s"
    assert traces[0].args == (1, "material_generate", "RuntimeError")
    assert traces[0].exc_info[2] is provider_error.__traceback__
    assert "wiki_build_llm_failed model_id=1 failed_stage=material_generate error_type=RuntimeError" in caplog.text
    assert "SafeLogException: RuntimeError" in caplog.text
    assert "provider-secret-sentinel" not in caplog.text


@pytest.mark.django_db
def test_build_from_material_uses_parsed_markdown_instead_of_summary(monkeypatch):
    from apps.opspilot.models import Material, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="raw", ai_summary="LOSSY SUMMARY")
    seen = {}

    def capture_pages(kb, source_text, llm_model_id):
        seen["text"] = source_text
        return list(_FAKE_PAGES)

    _patch_parsed_markdown(monkeypatch, "# Full Markdown\n\ncritical detail")
    _stub_generated_pages(monkeypatch, build_service, capture_pages)

    build_service.build_from_material(material, llm_model_id=1)

    assert seen["text"] == "# Full Markdown\n\ncritical detail"


@pytest.mark.django_db
def test_build_from_material_extracts_facts_from_entire_long_markdown(monkeypatch):
    from apps.opspilot.models import KnowledgePage, Material, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="raw")
    tail_marker = "TAIL_COMPONENT_NEEDS_PAGE"
    long_markdown = ("head content\n" * 900) + f"\n{tail_marker} 是长文档后半段的重要组件。"
    seen = {}

    def capture_pages(kb, source_text, llm_model_id):
        seen["text"] = source_text
        return [{"page_type": "entity", "title": tail_marker, "tags": ["tail"], "body": "尾部组件正文"}]

    _patch_parsed_markdown(monkeypatch, long_markdown)
    _stub_generated_pages(monkeypatch, build_service, capture_pages)

    record = build_service.build_from_material(material, llm_model_id=1)

    assert record.counts["new"] == 1
    assert KnowledgePage.objects.filter(knowledge_base=kb, title=tail_marker).exists()
    assert tail_marker in seen["text"]


@pytest.mark.django_db
def test_generate_pages_prompt_asks_for_granular_entity_pages(monkeypatch):
    from apps.opspilot.models import WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S")
    seen = {}

    def fake_invoke(llm_model_id, prompt):
        seen["prompt"] = prompt
        return '{"pages":[]}'

    monkeypatch.setattr(build_service, "_invoke_llm", fake_invoke)

    build_service._llm_generate_pages(kb, "组件表格: CMDB JOB GSE BKDATA", llm_model_id=1)

    assert "独立实体页" in seen["prompt"]
    assert "表格行" in seen["prompt"]


@pytest.mark.django_db
def test_build_no_model_yields_zero_pages():
    from apps.opspilot.models import BuildRecord, KnowledgePage, Material, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], introduction="简介")
    material = _material(kb, name="m", ai_summary="x")
    with pytest.raises(build_service.BuildOutputInvalid, match="build_output_empty_pages"):
        build_service.build_from_material(material, llm_model_id=None)
    record = BuildRecord.objects.get(knowledge_base=kb)
    material.refresh_from_db()
    assert record.status == "failed"
    assert record.stage == "failed"
    assert KnowledgePage.objects.filter(knowledge_base=kb).count() == 0
    assert material.status == "build_failed"


@pytest.mark.django_db
def test_build_from_material_marks_record_failed_and_material_done_on_error(monkeypatch):
    from apps.opspilot.models import BuildRecord, Material, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
    material = _material(kb, name="m", text_content="raw")

    def raise_generate(kb, source_text, llm_model_id):
        raise RuntimeError("generate failed")

    _stub_generated_pages(monkeypatch, build_service, raise_generate)

    with pytest.raises(RuntimeError, match="generate failed"):
        build_service.build_from_material(material, llm_model_id=1)

    record = BuildRecord.objects.get(knowledge_base=kb)
    material.refresh_from_db()
    assert record.status == "failed"
    assert record.stage == "failed"
    assert record.errors == ["generate failed"]
    assert material.status == "build_failed"


@pytest.mark.django_db
class TestBuildViews:
    def test_material_build_action_and_listings(self, api_client, monkeypatch):
        from apps.opspilot.models import Material, WikiKnowledgeBase
        from apps.opspilot.services.wiki import build_service

        kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S", introduction="简介")
        material = _material(kb, name="m", ai_summary="重启服务摘要")
        _stub_generated_pages(monkeypatch, build_service)
        resp = api_client.post(f"/api/v1/opspilot/wiki_mgmt/material/{material.id}/build/", {}, format="json")
        assert resp.status_code == 200, resp.content
        assert resp.json()["data"]["status"] == "success"

        pages = api_client.get(f"/api/v1/opspilot/wiki_mgmt/page/?knowledge_base={kb.id}")
        assert pages.status_code == 200
        titles = [p["title"] for p in pages.json()["data"]["items"]]
        assert "重启服务" in titles

        records = api_client.get(f"/api/v1/opspilot/wiki_mgmt/build_record/?knowledge_base={kb.id}")
        assert records.status_code == 200
        assert records.json()["data"]["count"] == 1
        assert len(records.json()["data"]["items"]) == 1

    def test_build_record_detail_includes_ordered_affected_page_details(self, api_client):
        from apps.opspilot.models import BuildRecord, KnowledgePage, WikiKnowledgeBase

        kb = WikiKnowledgeBase.objects.create(name="kb", team=[1], purpose_md="# P", schema_md="# S")
        first = KnowledgePage.objects.create(
            knowledge_base=kb,
            page_type="concept",
            title="蓝鲸平台概述",
            status="active",
        )
        second = KnowledgePage.objects.create(
            knowledge_base=kb,
            page_type="entity",
            title="作业平台",
            status="source_invalid",
        )
        record = BuildRecord.objects.create(
            knowledge_base=kb,
            trigger="material",
            stage="done",
            status="success",
            affected_pages=[second.id, 999999, first.id],
        )

        resp = api_client.get(f"/api/v1/opspilot/wiki_mgmt/build_record/{record.id}/")

        assert resp.status_code == 200, resp.content
        data = resp.json()["data"]
        assert data["affected_pages"] == [second.id, 999999, first.id]
        assert data["affected_page_details"] == [
            {
                "id": second.id,
                "title": "作业平台",
                "page_type": "entity",
                "status": "source_invalid",
            },
            {
                "id": first.id,
                "title": "蓝鲸平台概述",
                "page_type": "concept",
                "status": "active",
            },
        ]


def _decision_material(kb, name, content_hash):
    from apps.opspilot.models import Material, MaterialVersion

    material = Material.objects.create(
        knowledge_base=kb,
        name=name,
        material_type="text",
        text_content=f"source-{name}",
        content_hash=content_hash,
        source_identity=f"text:{name}",
    )
    version = MaterialVersion.objects.create(material=material, content_hash=content_hash)
    material.current_version = version
    material.save(update_fields=["current_version", "updated_at"])
    return material, version


def _decision_page(kb, material, material_version, body="knowledge-a", title="共享知识"):
    from apps.opspilot.models import PageEvidence

    page = _page(
        kb,
        page_type="concept",
        title=title,
        body=body,
        contribution="human",
    )
    PageEvidence.objects.create(
        page=page,
        material=material,
        material_version=material_version,
    )
    return page


def _mock_decision_build_pages(monkeypatch, build_service, bodies):
    _stub_generated_pages(
        monkeypatch,
        build_service,
        lambda kb, source_text, llm_model_id: [
            {
                "page_type": "concept",
                "title": "共享知识",
                "tags": [],
                "body": bodies[source_text],
            }
        ],
    )


@pytest.mark.django_db
def test_build_replays_approved_full_source_set_when_incoming_role_reverses(monkeypatch):
    from apps.opspilot.models import CheckItem, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.check_service import decide_check

    kb = WikiKnowledgeBase.objects.create(name="kb-decision-build", team=[1], schema_md="# schema")
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, version_b = _decision_material(kb, "B", "hash-b")
    page = _decision_page(kb, material_a, version_a)
    _mock_decision_build_pages(
        monkeypatch,
        build_service,
        {"source-A": "knowledge-a", "source-B": "knowledge-b"},
    )

    first = build_service.build_from_material(material_b, llm_model_id=1, operator="admin")
    check = CheckItem.objects.get(knowledge_base=kb, check_type="cannot_merge", status="open")

    assert first.counts["pending_review"] == 1
    assert {(item["material_id"], item["content_hash"]) for item in check.decision_context["participants"]} == {
        (material_a.id, version_a.content_hash),
        (material_b.id, version_b.content_hash),
    }
    assert check.decision_context["incoming"] == {
        "material_id": material_b.id,
        "material_version_id": version_b.id,
        "content_hash": version_b.content_hash,
    }

    rule = decide_check(check, "use_new", operator="admin")
    version_count = PageVersion.objects.filter(page=page).count()
    second = build_service.build_from_material(material_a, llm_model_id=1, operator="admin")

    assert second.counts == _counts(unchanged=1)
    assert not CheckItem.objects.filter(knowledge_base=kb, status="open").exists()
    assert PageVersion.objects.filter(page=page).count() == version_count
    action = second.inputs["source_trace"]["page_actions"][0]
    assert action["decision_reused"] is True
    assert action["rule_id"] == rule.id
    assert action["action"] == "use_new"


@pytest.mark.django_db
def test_build_same_candidate_body_is_unchanged_without_candidate(monkeypatch):
    from apps.opspilot.models import CheckItem, PageEvidence, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service

    kb = WikiKnowledgeBase.objects.create(name="kb-build-same-body", team=[1], schema_md="# schema")
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, version_b = _decision_material(kb, "B", "hash-b")
    page = _decision_page(kb, material_a, version_a, body="same body")
    _mock_decision_build_pages(
        monkeypatch,
        build_service,
        {"source-A": "same body", "source-B": "same body"},
    )

    build = build_service.build_from_material(material_b, llm_model_id=1)

    assert build.counts == _counts(unchanged=1)
    assert not CheckItem.objects.filter(knowledge_base=kb).exists()
    assert PageVersion.objects.filter(page=page).count() == 1
    evidence = PageEvidence.objects.get(page=page, material=material_b)
    assert evidence.material_version_id == version_b.id
    locator = json.loads(evidence.locator)
    assert locator["material_version_id"] == version_b.id
    assert locator["kind"] == "material_chunk"

    repeated = build_service.build_from_material(material_b, llm_model_id=1)

    evidence.refresh_from_db()
    assert repeated.counts["unchanged"] == 1
    assert PageEvidence.objects.filter(page=page, material=material_b).count() == 1
    assert evidence.material_version_id == version_b.id
    assert json.loads(evidence.locator) == locator


@pytest.mark.django_db
@pytest.mark.parametrize("signature_change", ["content_hash", "source_set", "introduction"])
def test_build_changed_decision_signature_requires_new_decision(monkeypatch, signature_change):
    from apps.opspilot.models import CheckItem, PageEvidence, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.check_service import decide_check

    kb = WikiKnowledgeBase.objects.create(
        name=f"kb-build-signature-{signature_change}",
        team=[1],
        introduction="初始简介",
    )
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, _version_b = _decision_material(kb, "B", "hash-b")
    page = _decision_page(kb, material_a, version_a)
    _mock_decision_build_pages(
        monkeypatch,
        build_service,
        {"source-A": "knowledge-a-changed", "source-B": "knowledge-b"},
    )

    build_service.build_from_material(material_b, llm_model_id=1)
    first_check = CheckItem.objects.get(knowledge_base=kb, status="open")
    decide_check(first_check, "use_new", operator="admin")

    if signature_change == "content_hash":
        from apps.opspilot.models import MaterialVersion

        new_version = MaterialVersion.objects.create(material=material_a, content_hash="hash-a-v2")
        material_a.current_version = new_version
        material_a.content_hash = new_version.content_hash
        material_a.save(update_fields=["current_version", "content_hash", "updated_at"])
    elif signature_change == "source_set":
        material_c, version_c = _decision_material(kb, "C", "hash-c")
        PageEvidence.objects.create(
            page=page,
            material=material_c,
            material_version=version_c,
        )
    else:
        kb.introduction = "变更后的简介"
        kb.save(update_fields=["introduction", "updated_at"])

    build = build_service.build_from_material(material_a, llm_model_id=1)

    assert build.counts["pending_review"] == 1
    assert CheckItem.objects.filter(knowledge_base=kb, status="open").count() == 1


@pytest.mark.django_db
def test_build_alias_subject_replays_canonical_rule(monkeypatch):
    from apps.opspilot.models import CheckItem, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.check_service import decide_check

    canonical = "配置平台"
    kb = WikiKnowledgeBase.objects.create(
        name="kb-build-alias-replay",
        team=[1],
        schema_md="# schema",
        generation_rules={"title_aliases": [{"canonical": canonical, "aliases": ["CMDB"]}]},
    )
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, _version_b = _decision_material(kb, "B", "hash-b")
    page = _decision_page(kb, material_a, version_a, title="CMDB")
    _stub_generated_pages(
        monkeypatch,
        build_service,
        [
            {
                "page_type": "concept",
                "title": canonical,
                "tags": [],
                "body": "candidate body",
            }
        ],
    )
    _stub_conflict_routing(
        monkeypatch,
        {
            0: {
                "old_page_id": page.id,
                "same_subject": True,
                "relation": "conflict",
                "reason": "canonical alias",
            }
        },
    )

    first = build_service.build_from_material(material_b, llm_model_id=1)
    check = CheckItem.objects.get(knowledge_base=kb, status="open")

    assert first.counts["pending_review"] == 1
    assert check.decision_context["subject_key"] == f"page::concept::{canonical}"
    rule = decide_check(check, "keep_current", operator="admin")
    assert rule is not None

    second = build_service.build_from_material(material_b, llm_model_id=1)

    assert second.counts["pending_review"] == 0
    assert second.counts["unchanged"] == 1
    assert not CheckItem.objects.filter(knowledge_base=kb, status="open").exists()
    trace = second.inputs["source_trace"]["page_actions"][0]
    assert trace["decision_reused"] is True
    assert trace["rule_id"] == rule.id


@pytest.mark.django_db
def test_build_stale_page_instance_does_not_replay_after_manual_edit(monkeypatch):
    from apps.opspilot.models import CheckItem, KnowledgePage, PageVersion, WikiKnowledgeBase
    from apps.opspilot.services.wiki import build_service
    from apps.opspilot.services.wiki.check_service import decide_check

    kb = WikiKnowledgeBase.objects.create(name="kb-build-stale-page", team=[1], schema_md="# schema")
    material_a, version_a = _decision_material(kb, "A", "hash-a")
    material_b, _version_b = _decision_material(kb, "B", "hash-b")
    page = _decision_page(kb, material_a, version_a, body="approved current")
    _mock_decision_build_pages(
        monkeypatch,
        build_service,
        {"source-A": "approved current", "source-B": "candidate body"},
    )

    build_service.build_from_material(material_b, llm_model_id=1)
    first_check = CheckItem.objects.get(knowledge_base=kb, status="open")
    rule = decide_check(first_check, "keep_current", operator="admin")
    original_resolve = build_service.resolve_knowledge_conflict
    edited = {}

    def edit_before_resolve(stale_page, *args, **kwargs):
        if not edited:
            stale_current_id = stale_page.current_version_id
            stale_page.page_versions.filter(is_current=True).update(is_current=False)
            latest = stale_page.page_versions.order_by("-no").first()
            manual_version = PageVersion.objects.create(
                page_id=stale_page.id,
                no=latest.no + 1,
                body="manual edit after approval",
                change_type="human_edit",
                is_current=True,
            )
            KnowledgePage.objects.filter(pk=stale_page.id).update(current_version=manual_version)
            edited.update(
                {
                    "manual_version_id": manual_version.id,
                    "stale_current_id": stale_current_id,
                }
            )
        return original_resolve(stale_page, *args, **kwargs)

    monkeypatch.setattr(build_service, "resolve_knowledge_conflict", edit_before_resolve)

    second = build_service.build_from_material(material_b, llm_model_id=1)

    new_check = CheckItem.objects.get(knowledge_base=kb, status="open")
    page.refresh_from_db()
    rule.refresh_from_db()
    assert edited["stale_current_id"] != edited["manual_version_id"]
    assert second.counts["pending_review"] == 1
    assert second.counts["unchanged"] == 0
    assert new_check.decision_context["locked_current_version_id"] == edited["manual_version_id"]
    assert not second.inputs["source_trace"]["page_actions"][0].get("decision_reused")
    assert rule.replay_count == 0


def test_invalid_wiki_output_preserves_retry_contract_without_logging_payload(monkeypatch, caplog):
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    secret = "private-output-sentinel"
    calls = []

    def invoke(_model_id, prompt, *, stage, **kwargs):
        calls.append((stage, prompt))
        return secret if len(calls) == 1 else '{"pages":[{"title":"主题","body":"内容"}]}'

    monkeypatch.setattr(build_service, "_invoke_llm", invoke)
    pages = build_service._generate_and_finalize_pages(
        llm_model_id=4,
        prompt="base",
        budget=None,
        stage="material_generate",
        output_reserve=500,
        kb=SimpleNamespace(pk=8),
        structure_revision=SimpleNamespace(structure_snapshot={}),
        source_metadata={},
    )
    assert pages[0]["title"] == "主题"
    assert pages[0]["page_type"] == "concept"
    assert [stage for stage, prompt in calls] == ["material_generate", "material_generate_retry_2"]
    assert secret in calls[1][1]
    warnings = [record for record in caplog.records if record.name == "opspilot"]
    assert [(item.msg, item.args) for item in warnings] == [
        ("wiki_build_output_invalid %s reason=%s output_chars=%s candidate_chars=%s", ("chunk=?", "missing_json", len(secret), 0)),
        ("wiki_build_generate_retry stage=%s attempt=%s/%s error_type=%s", ("material_generate", 1, 2, "BuildOutputInvalid")),
        ("wiki_build_coerced_page_type kb_id=%s page_index=%s", (8, 1)),
    ]
    assert "wiki_build_generate_retry stage=material_generate attempt=1/2 error_type=BuildOutputInvalid" in caplog.text
    assert not any(item.exc_info for item in warnings)
    assert secret not in caplog.text


def test_wiki_repair_failure_keeps_original_exception_and_legacy_diagnostics(monkeypatch, caplog):
    from apps.opspilot.services.wiki import build_service

    secret = "repair-secret-sentinel"
    malformed = "{" + secret + "}"
    repair_failure = ValueError(secret)

    def fail(candidate):
        raise repair_failure

    monkeypatch.setattr(build_service.json_repair, "loads", fail)
    errors = []
    assert build_service._parse_pages(malformed, errors_collector=errors) == []
    assert len(errors) == 1 and secret in errors[0]
    with pytest.raises(build_service.BuildOutputInvalid) as failure:
        build_service._parse_pages(malformed, strict=True)
    assert str(failure.value) == "build_output_invalid_json: " + errors[0]
    assert isinstance(failure.value.__cause__, json.JSONDecodeError)
    assert failure.value.__context__ is repair_failure
    assert "reason=repair_failed" in caplog.text
    monkeypatch.setattr(build_service.json_repair, "loads", lambda _: {"pages": [{"title": secret}]})
    assert build_service._parse_pages(malformed, strict=True) == [{"title": secret}]
    repaired = caplog.records[-1]
    assert repaired.msg == "wiki_build_output_json_repaired %s error_type=%s output_chars=%s candidate_chars=%s"
    assert repaired.args == ("chunk=?", "JSONDecodeError", len(malformed), len(malformed))
    assert "wiki_build_output_json_repaired chunk=? error_type=JSONDecodeError" in caplog.text
    assert secret not in caplog.text


def test_wiki_topic_promotion_and_empty_results_do_not_log_titles(caplog):
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    secret = "private-title-sentinel"
    context = {
        "kb": SimpleNamespace(pk=18),
        "structure_revision": SimpleNamespace(structure_snapshot={}),
        "source_metadata": {"source_title": secret},
    }
    rows = [{"title": secret, "page_type": kind, "body": body} for kind, body in (("index", secret), ("concept", ""), ("source", secret))]
    result = build_service._finalize_material_pages(rows, **context)
    assert result[0]["title"] == secret + "·主题摘录"
    with pytest.raises(build_service.BuildOutputInvalid, match="build_output_empty_pages"):
        build_service._finalize_material_pages(rows[:1], **context)
    assert "wiki_build_dropped_derived_page kb_id=18 page_index=1" in caplog.text
    assert "wiki_build_dropped_empty_body_page kb_id=18 page_index=2" in caplog.text
    assert "wiki_build_promoted_source_to_topic kb_id=18 count=1" in caplog.text
    assert "wiki_build_finalize_empty_pages kb_id=18 source_candidates=0" in caplog.text
    assert secret not in caplog.text


def test_contact_target_ties_and_existing_section_preserve_input_pages():
    from apps.opspilot.services.wiki import build_service

    source = "邮箱: oncall@example.invalid"
    topic = {"title": "值班", "body": "# 值班\n正文", "page_type": "concept"}
    appendix = {"title": "其他", "body": "## 联系方式\n- 原有", "page_type": "source"}
    pages = [topic, dict(topic), appendix]
    first, second, last = build_service.ensure_contact_facts_preserved(source, pages)
    assert first["body"].startswith("# 值班\n\n## 联系方式\n\n- 邮箱: oncall@example.invalid")
    assert second == topic
    assert last["body"] == "## 联系方式\n- 原有\n- 邮箱: oncall@example.invalid\n"
    assert pages[0]["body"] == "# 值班\n正文"
    assert appendix["body"] == "## 联系方式\n- 原有"


def test_source_locator_preserves_duplicate_tag_weights_and_first_chunk_on_ties():
    import json
    from types import SimpleNamespace

    from apps.opspilot.services.wiki import build_service

    material = SimpleNamespace(current_version_id=None)
    page = {"title": "topic", "tags": ["alpha"] * 5, "body": "a short"}
    chunks = [{"index": 1, "text": "ALPHA", "start": 6, "end": 11}, {"index": 0, "text": "Topic", "start": 0, "end": 5}]
    locator = json.loads(build_service._source_locator_for_page(material, "", page, chunks=chunks))
    assert (locator["chunk_index"], locator["snippet"]) == (0, "Topic")
    page["tags"].append("alpha")
    locator = json.loads(build_service._source_locator_for_page(material, "", page, chunks=chunks))
    assert (locator["chunk_index"], locator["snippet"]) == (1, "ALPHA")
