import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.opspilot.services.wiki import build_service
from apps.opspilot.services.wiki.colloquial_alias_service import parse_alias_payload
from apps.opspilot.services.wiki.conflict_candidate_routing_service import _parse_comparisons
from apps.opspilot.services.wiki.generation_navigation_service import _parse_semantic_overviews
from apps.opspilot.services.wiki.parsing.anthropic_vision_compat import AnthropicOpenAICompatClient
from apps.opspilot.services.wiki.parsing.pdf_hybrid_parser import describe_page_with_vision
from apps.opspilot.services.wiki.wiki_budget_service import LLMCallBudget
from apps.opspilot.services.wiki.wikilink_enrichment_service import parse_wikilink_suggestions

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "invalid",
    [
        {"same_subject": "false"},
        {"same_subject": False},
        {"relation": []},
        {"incoming_index": 0.5},
        {"incoming_index": False},
        {"relation": "unrelated"},
    ],
)
def test_malformed_comparisons_leave_pair_unresolved_but_keep_valid_pairs(invalid):
    pair = {"incoming_index": 0, "old_page_id": 1, "same_subject": True, "relation": "conflict"}
    raw = json.dumps({"comparisons": [{**pair, **invalid}, {**pair, "old_page_id": 2}]})
    assert _parse_comparisons(raw, {(0, 1), (0, 2)}) == {(0, 2): {"same_subject": True, "relation": "conflict", "reason": ""}}


def test_optional_enrichment_skips_invalid_items():
    assert _parse_comparisons('{"comparisons":1}', set()) == {}
    assert _parse_semantic_overviews('{"overviews":1}', {}) == {}
    assert _parse_semantic_overviews('{"overviews":[{"scope_key":"a","text":{},"referenced_page_ids":[1]}]}', {"a": {1}}) == {}
    assert _parse_semantic_overviews('{"overviews":[{"scope_key":"a","text":"A","referenced_page_ids":[1.1]}]}', {"a": {1}}) == {}
    assert parse_wikilink_suggestions('{"links":1}') == []
    assert parse_wikilink_suggestions('{"links":[{"term":1},{"term":"a","target":"b"}]}') == [{"term": "a", "target": "b"}]
    assert parse_alias_payload('{"pages":[{"page_id":1.1,"aliases":["wrong"]},{"page_id":2,"aliases":["ok",{}]}]}') == {2: ["ok"]}
    assert parse_alias_payload('{"aliases":[false,"ok"]}') == {None: ["ok"]}


@pytest.mark.parametrize("reason", ["length", "max_tokens", "tool_calls"])
def test_partial_wiki_update_does_not_become_body_or_consume_extra_budget(monkeypatch, reason):
    model = SimpleNamespace(openai_api_base="https://example.org", openai_api_key="key", model_name="test", vendor_id=None)
    query = Mock()
    query.get.return_value = model
    monkeypatch.setattr(build_service.LLMModel.objects, "select_related", lambda *_: query)

    def invoke(request, messages):
        request.extra_config.update(_isolated_finish_reason=reason, _isolated_usage={"prompt_tokens": 12, "completion_tokens": 5})
        return "partial"

    monkeypatch.setattr(build_service.LLMClientFactory, "invoke_isolated", invoke)
    budget = LLMCallBudget(max_calls=3, max_total_tokens=60000, scope="wiki_material:test")
    with pytest.raises(build_service.BuildOutputInvalid, match="incomplete"):
        build_service._invoke_llm(1, "update", budget=budget, stage="material_update_page:1")
    assert (budget.used_calls, budget.used_tokens) == (1, 17)
    assert build_service._invoke_llm(1, "optional") == ""


def test_invalid_page_body_is_not_stringified_as_content():
    with pytest.raises(build_service.BuildOutputInvalid):
        build_service._parse_pages('{"pages":[{"title":"ok","body":{"bad":1}}]}', strict=True)


def test_partial_pdf_description_falls_back_for_both_protocols():
    client = Mock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content="partial"))]
    )
    assert describe_page_with_vision(client, "vision", b"png", 1) is None
    client.messages.create.return_value = {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "partial"}]}
    assert describe_page_with_vision(AnthropicOpenAICompatClient(client), "vision", b"png", 1) is None


def test_markitdown_vision_does_not_receive_partial_caption():
    from apps.opspilot.services.wiki.material_service import _wrap_vision_client

    client = Mock()
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content="partial"))]
    )
    wrapped = _wrap_vision_client(client, material_id=1, model_name="vision")
    assert wrapped.chat.completions.create(model="vision", messages=[]).choices[0].message.content is None


def test_alias_model_failure_cannot_retry_outside_the_budget():
    from apps.opspilot.services.wiki.colloquial_alias_service import _invoke_alias_llm

    invoke = Mock(side_effect=TypeError("invalid model response"))
    budget = LLMCallBudget(max_calls=1, max_total_tokens=60000, scope="wiki_alias:test")
    with pytest.raises(TypeError):
        _invoke_alias_llm(invoke, 1, "aliases", budget=budget)
    invoke.assert_called_once()
    assert invoke.call_args.kwargs["budget"] is budget


def test_malformed_relation_alone_leaves_comparison_unresolved():
    raw = '{"comparisons":[{"incoming_index":0,"old_page_id":1,"same_subject":true,"relation":[]}]}'
    assert _parse_comparisons(raw, {(0, 1)}) == {}
