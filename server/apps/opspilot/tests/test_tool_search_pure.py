"""只用工具公开元数据验证搜索行为。"""

import pytest

from apps.opspilot.harness.tool_search import ToolIndex

pytestmark = pytest.mark.unit


def test_browse_and_ties_preserve_registration_order_without_a_page_limit():
    names = [f"item_{i}" for i in reversed(range(15))]
    index = ToolIndex({name: {"description": "available"} for name in names})
    assert index.search("  ") == names
    assert index.search("available") == names
    assert index.search("missing") == []
    assert index.search("!@#") == []
    assert ToolIndex({}).search("anything") == []


def test_exact_name_outranks_description_and_identifiers_are_searchable_by_part():
    index = ToolIndex(
        {
            "other": {"description": "render_pdf " * 10},
            "render_pdf": {"description": "long description " * 20},
            "fetchXMLDocument": {"module": "report_builder"},
        }
    )
    assert index.search(" RENDER_PDF ")[0] == "render_pdf"
    for term in ("fetch", "XML", "document", "report", "builder"):
        assert index.search(term) == ["fetchXMLDocument"]


def test_chinese_bigrams_match_inside_a_phrase_without_unrelated_single_character_hits():
    index = ToolIndex(
        {
            "summary": {"description": "查询监测数据"},
            "chart": {"description": "绘制网络延迟曲线"},
            "letter": {"description": "寄送信件到网点"},
        }
    )
    assert index.search("请查询网络延迟") == ["chart", "summary"]
    assert index.search("网络 chart") == ["chart"]
    assert index.search("网") == []


def test_nested_parameter_names_and_descriptions_exclude_values():
    field = {"description": "分组维度", "default": "sentinel", "examples": ["hidden"], "enum": ["private"]}
    schema = {"properties": {"items": {"items": {"anyOf": [{"properties": {"groupKey": field}}, {"type": "null"}]}}}}
    index = ToolIndex({"aggregate": {"parameters": schema, "secret": "credential"}})
    assert index.search("key") == ["aggregate"]
    assert index.search("维度") == ["aggregate"]
    assert index.search("sentinel hidden private credential") == []


def test_relevance_favors_rare_terms_and_normalizes_document_length():
    index = ToolIndex(
        {
            "common": {"description": "find " * 5},
            "long": {"description": "audit " + "padding " * 80},
            "short": {"description": "audit"},
            "another": {"description": "find"},
            "third": {"description": "find"},
        }
    )
    assert index.search("audit") == ["short", "long"]
    assert index.search("audit find")[0] == "short"
    assert index.search("find")[0] == "common"
