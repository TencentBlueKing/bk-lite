import pytest


@pytest.mark.django_db
def test_short_material_build_uses_one_budgeted_generation_call(monkeypatch, wiki_factory):
    from apps.opspilot.models import KnowledgePage
    from apps.opspilot.services.wiki import build_service

    kb = wiki_factory.bootstrapped_knowledge_base()
    mat = wiki_factory.ready_material(knowledge_base=kb, text_content="raw text")
    calls = []

    def fake_invoke(llm_model_id, prompt, *, budget, stage, **kwargs):
        if stage == "material_generate":
            calls.append((prompt, budget))
        return '{"pages":[{"page_type":"concept","title":"P1","tags":[],"body":"from facts"}]}'

    monkeypatch.setattr(build_service, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(build_service, "window_tokens_for_model_id", lambda model_id: 32000)
    build = build_service.build_from_material(mat, llm_model_id=123)

    assert build.status == "success"
    ((prompt, budget),) = calls
    assert "raw text" in prompt
    assert budget is not None
    page = KnowledgePage.objects.get(knowledge_base=kb, title="P1")
    assert page.current_version.body == "from facts"
