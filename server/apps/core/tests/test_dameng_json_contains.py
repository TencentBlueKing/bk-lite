import re

import pytest
from django.db.models.fields.json import JSONField

from apps.core.db_patches import dameng


@pytest.fixture
def contains_lookup():
    original = JSONField.class_lookups.get("contains")
    dameng._patch_jsonfield_contains_lookup()
    try:
        yield JSONField().get_lookup("contains")
    finally:
        if original is None:
            JSONField.class_lookups.pop("contains", None)
        else:
            JSONField.register_lookup(original)


class _JsonColumn:
    output_field = JSONField()


def _sql(lookup_cls, value, lhs="categories", lhs_params=()):
    lookup = lookup_cls(_JsonColumn(), value)
    lookup.process_lhs = lambda compiler, connection, _lhs=lhs, _params=tuple(lhs_params): (_lhs, list(_params))
    return lookup.as_sql(None, None)


def _like(text, pattern):
    parts = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "\\" and index + 1 < len(pattern) and pattern[index + 1] in {"%", "_"}:
            parts.append(re.escape(pattern[index + 1]))
            index += 2
            continue
        if char == "%":
            parts.append(".*")
        elif char == "_":
            parts.append(".")
        else:
            parts.append(re.escape(char))
        index += 1
    return re.fullmatch("".join(parts), text) is not None


def _matches(text, params):
    group_size = 7
    groups = [params[index : index + group_size] for index in range(0, len(params), group_size)]
    return all(any(_like(text, pattern) for pattern in group) for group in groups)


def test_list_of_strings_matches_element_inside_longer_array(contains_lookup):
    sql, params = _sql(contains_lookup, ["network"])

    assert " OR " in sql
    assert _matches('["network", "storage"]', params)
    assert _matches('["network","storage"]', params)
    assert _matches('["storage", "network"]', params)
    assert _matches('["network"]', params)
    assert not _matches('["storage"]', params)


def test_list_of_strings_requires_every_element(contains_lookup):
    _sql_text, params = _sql(contains_lookup, ["host", "network"])

    assert _matches('["host", "network", "database", "middleware"]', params)
    assert not _matches('["network", "storage"]', params)


def test_scalar_still_matches_array_element_and_rejects_prefix(contains_lookup):
    _sql_text, string_params = _sql(contains_lookup, "network")
    _number_sql, number_params = _sql(contains_lookup, 1)

    assert _matches('["network", "storage"]', string_params)
    assert not _matches('["network_cli"]', string_params)
    assert _matches("[1, 2]", number_params)
    assert _matches("[2,1]", number_params)
    assert not _matches("[10, 2]", number_params)
    assert not _matches("[21]", number_params)


def test_key_path_params_stay_beside_each_like_pattern(contains_lookup):
    path = '$."pages"'
    lhs = 'JSON_EXTRACT("related", %s)'
    sql, params = _sql(contains_lookup, [5], lhs=lhs, lhs_params=[path])

    assert sql.count("%s") == len(params) == 14
    patterns = params[1::2]
    assert params == [item for pattern in patterns for item in (path, pattern)]
    assert _matches("[5, 9]", patterns)
    assert not _matches("[9]", patterns)

    scalar_sql, scalar_params = _sql(contains_lookup, 5, lhs=lhs, lhs_params=[path])
    assert scalar_sql.count("%s") == len(scalar_params) == 14
    assert scalar_params == [item for pattern in scalar_params[1::2] for item in (path, pattern)]


def test_dict_and_object_list_stay_whole_document_like(contains_lookup):
    dict_sql, dict_params = _sql(contains_lookup, {"type": "instance"})
    object_sql, object_params = _sql(contains_lookup, [{"credential_source": "vault", "vault_credential_id": "crd-1"}])

    assert dict_sql == "categories LIKE %s"
    assert dict_params == ['%{"type": "instance"}%']
    assert object_sql == "categories LIKE %s"
    assert object_params == ['%[{"credential\\_source": "vault", "vault\\_credential\\_id": "crd-1"}]%']
