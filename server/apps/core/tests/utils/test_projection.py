from types import SimpleNamespace

import pytest

from apps.core.utils.projection import pick_attrs, pick_items, pick_optional_items


def test_projection_keeps_order_and_references_and_omits_unlisted_fields():
    source = SimpleNamespace(value=[], internal="not public", label=None)
    data = pick_attrs(source, "label", "value")
    assert list(data) == ["label", "value"]
    assert data["label"] is None
    assert data["value"] is source.value


def test_projection_propagates_the_first_attribute_failure_without_reading_ahead():
    error = AttributeError("not loaded")
    reads = []

    class Row:
        @property
        def name(self):
            reads.append("name")
            return "item"

        @property
        def detail(self):
            reads.append("detail")
            raise error

    with pytest.raises(AttributeError) as caught:
        pick_attrs(Row(), "name", "detail", "name")
    assert caught.value is error
    assert reads == ["name", "detail"]


def test_required_items_keep_order_and_propagate_the_first_missing_key():
    source = {"zero": 0, "value": [], "extra": True}
    result = pick_items(source, "value", "zero")
    assert list(result) == ["value", "zero"]
    assert result["value"] is source["value"]
    assert result["zero"] == 0
    with pytest.raises(KeyError) as caught:
        pick_items(source, "zero", "missing", "other")
    assert caught.value.args == ("missing",)


def test_optional_items_keep_missing_keys_without_triggering_missing_hook():
    class Row(dict):
        def __missing__(self, key):
            raise AssertionError(key)

    source = Row(empty="", flag=False, null=None, extra=1)
    result = pick_optional_items(source, "null", "missing", "flag", "empty")
    assert list(result.items()) == [("null", None), ("missing", None), ("flag", False), ("empty", "")]
