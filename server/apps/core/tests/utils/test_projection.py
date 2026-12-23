from types import SimpleNamespace

import pytest

from apps.core.utils.projection import pick_attrs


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
