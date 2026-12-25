from copy import deepcopy

import pytest
from rest_framework import serializers

from apps.core.openapi.registry import Endpoint
from apps.core.openapi.serializers import PaginatedRequestSerializer
from scripts.check_openapi import contract, declared_impact, differences, response_errors

pytestmark = pytest.mark.unit


class Query(PaginatedRequestSerializer):
    published_examples = ({"page": 1},)


class Item(serializers.Serializer):
    name = serializers.CharField(help_text="实例名称")


class Page(serializers.Serializer):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": []},)
    count = serializers.IntegerField(help_text="实例总数")
    page = serializers.IntegerField(help_text="当前页")
    page_size = serializers.IntegerField(help_text="每页上限")
    items = Item(many=True, help_text="实例列表")


def listing(page, page_size, team):
    return {"count": 0, "page": page, "page_size": page_size, "items": []}


def example(request=Query, response=Page):
    ep = Endpoint("demo", "items", "GET", listing, request, "team_list", response, summary="分页查询实例")
    return contract(ep)


def test_gate_allows_untouched_debt_but_rejects_new_edits_and_removal():
    key = "GET demo/items"
    old = {key: example(response=None)}
    assert not differences(old, old)
    assert "response_schema" in str(differences({}, old))
    changed = deepcopy(old)
    changed[key]["summary"] = "新的含义"
    assert key in differences(old, changed)
    assert key in differences(old, {})
    assert not differences(old, {key: example()})


def test_nested_description_and_paging_are_required():
    class Broken(serializers.Serializer):
        id = serializers.IntegerField()

    class Incomplete(serializers.Serializer):
        items = Broken(many=True, help_text="项目")

    errors = str(example(response=Incomplete)["issues"])
    assert "items[].id" in errors
    assert "page_size" in errors

    class Unpaged(serializers.Serializer):
        pass

    assert "page_size" in str(example(request=Unpaged)["issues"])


def test_previously_published_field_breaks_are_rejected():
    old = example()
    new = deepcopy(old)
    new["request"]["required"] = ["page"]
    del new["response"]["properties"]["data"]["properties"]["items"]["items"]["properties"]["name"]
    errors = str(differences({"GET demo/items": old}, {"GET demo/items": new}))
    assert "page" in errors and "items[].name" in errors


def test_actual_payload_checks_shape_and_bounds_without_echoing_data():
    schema = example()["response"]
    data = {"count": 1, "items": [{"name": "secret-sentinel"}], "page": 1, "page_size": 1}
    assert not response_errors(schema, {"result": True, "data": data})
    data["items"].append({"name": 1})
    errors = str(response_errors(schema, {"result": True, "data": data}))
    assert "name" in errors and "page_size" in errors and "secret-sentinel" not in errors


def test_validation_changes_and_declared_business_impact_are_checked():
    class NewQuery(Query):
        def validate_page(self, value):
            return min(100, value)

    key = "GET demo/items"
    before = {key: example(response=None)}
    assert not differences(before, before)
    assert key in differences(before, before, [key])
    assert key in differences(before, {key: example(request=NewQuery, response=None)})


def test_legacy_array_must_switch_to_a_page_when_requested():
    class Legacy(Page):
        legacy_array = True

    row = example(response=Legacy)
    assert not row["issues"]
    legacy = {"result": True, "data": [{"name": "a"}]}
    assert not response_errors(row["response"], legacy)
    assert response_errors(row["response"], legacy, {"page": 1})
    assert not response_errors(row["response"], {"result": True, "data": listing(1, 20, [])}, {"page_size": 20})


def test_response_cannot_silently_drop_legacy_variant():
    class Legacy(Page):
        legacy_array = True

    key = "GET demo/items"
    assert differences({key: example(response=Legacy)}, {key: example()})


def test_invalid_documented_example_and_unpaged_array_are_rejected():
    class Invalid(Query):
        published_examples = ({"page": "wrong"},)

    class Array(Item):
        published_many = True

    class Empty(serializers.Serializer):
        pass

    assert "示例" in str(example(Invalid)["issues"])
    assert "分页" in str(example(Empty, Array)["issues"])


def test_pr_business_impact_uses_method_and_path_only():
    text = "notes\nOpenAPI-Affects: GET cmdb/instance\nOpenAPI-Affects: PUT cmdb/instance\nOpenAPI-Affects: --base somefile"
    assert declared_impact(text) == ["GET cmdb/instance", "PUT cmdb/instance"]


def test_permission_scope_cannot_change_silently():
    key = "GET demo/items"
    old = example()
    assert differences({key: old}, {key: {**old, "team_free": True}})
    assert differences({key: old}, {key: {**old, "permission": ["app", "view"]}})


def test_only_confirmed_retirement_with_valid_replacement_passes():
    old, new = "GET monitor/metrics/trend", "GET monitor/metrics/history"
    row = example()
    assert not differences({old: row}, {new: row})
    assert old in differences({old: row}, {})
    assert old in differences({old: row}, {new: example(response=None)})
    assert old in differences({}, {old: row, new: row})
    assert old in differences({}, {new: row}, affected=[old])
    assert "GET demo/items" in differences({"GET demo/items": row}, {new: row})
