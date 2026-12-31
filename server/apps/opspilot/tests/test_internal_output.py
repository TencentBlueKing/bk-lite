from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from apps.opspilot.metis.llm.common.anthropic_compatible_adapter import _build_ai_message
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _parse_coverage
from apps.opspilot.metis.ocr.olm_ocr import OlmOcr


@pytest.mark.parametrize(
    "raw",
    [
        '{"covered":false,"missing":[{"quote":"高度20"}]}',
        '{"covered":true,"missing":[{"quote":"20个单位"}]}',
        '{"covered":false,"missing":1}',
        '{"covered":true,"ask_user":true}',
        '{"covered":false,"missing":[{"quote":"20个单位"}]',
    ],
)
def test_unsupported_or_contradictory_evidence_is_unknown(raw):
    assert _parse_coverage(raw, "设置为20个单位") is None


def test_anthropic_truncation_reaches_text_consumer():
    from apps.opspilot.metis.llm.common.internal_output import completed_text

    payload = {"content": [{"type": "text", "text": "partial"}], "stop_reason": "max_tokens"}
    with pytest.raises(ValueError):
        completed_text(_build_ai_message(payload))


def test_only_final_text_blocks_become_content():
    from apps.opspilot.metis.llm.common.internal_output import completed_text

    blocks = [{"type": "reasoning", "text": "private"}, {"type": "text", "text": "<p>结果</p>"}]
    assert completed_text(SimpleNamespace(content=blocks, response_metadata={"finish_reason": "stop"})) == "<p>结果</p>"
    assert completed_text("") == ""
    with pytest.raises(ValueError):
        completed_text(SimpleNamespace(content=blocks[:1]))


def test_ocr_provider_failure_never_becomes_document_content():
    ocr = OlmOcr.__new__(OlmOcr)
    ocr.client = Mock()
    ocr.model = "unit"
    call = ocr.client.chat.completions.create
    failure = RuntimeError("private sentinel")
    call.side_effect = failure
    with pytest.raises(RuntimeError) as caught:
        ocr._perform_ocr("sample")
    assert caught.value is failure
    call.side_effect = None
    choice = SimpleNamespace(finish_reason="length", message=SimpleNamespace(content="partial"))
    call.return_value = SimpleNamespace(choices=[choice])
    with pytest.raises(ValueError):
        ocr._perform_ocr("sample")
    choice.finish_reason = "stop"
    assert ocr._perform_ocr("sample") == "partial"


def test_history_report_must_finish_even_when_array_is_parseable(monkeypatch):
    from apps.opspilot.services import history_analysis as history

    model = SimpleNamespace(enabled=True, vendor_id=None, model_name="test", protocol_type="openai", openai_api_key="", openai_api_base="")
    task = SimpleNamespace(skill=SimpleNamespace(llm_model=model), objective="quality", locale="zh", focus="")
    response = SimpleNamespace(content='[{"finding":"a","suggestion":"b","evidence":[1]}]', response_metadata={"finish_reason": "length"})
    monkeypatch.setattr(history.LLMClientFactory, "create_client", lambda *a, **kw: SimpleNamespace(invoke=lambda messages: response))
    with pytest.raises(history.AnalysisFailure):
        history.analyze_turns(task, [])


def test_dashboard_unknown_does_not_claim_satisfaction_or_block():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _drop_satisfied_quotes

    raw = '{"covered":false,"missing":[{"quote":"更易读"}]}'
    parsed = _parse_coverage(raw, "更易读")
    assert _drop_satisfied_quotes(parsed, {"layout": []}) is None
