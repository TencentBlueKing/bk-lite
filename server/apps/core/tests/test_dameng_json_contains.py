"""Dameng JSONField __contains must keep array-element containment.

PostgreSQL ``@>`` treats ``["network"]`` as "array contains this element".
The Dameng lookup stores JSON as text and must match the same rows, including
multi-element arrays such as SNMP categories ``["network", "storage"]``.
"""

import re
from types import SimpleNamespace

import pytest
from django.db.models.fields.json import JSONField

from apps.core.db_patches import dameng
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.credential import Credential, CredentialType
from apps.system_mgmt.services.credential_service import create_credential, list_types, page_credentials, query_credentials, seed_builtin_types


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


@pytest.fixture
def dameng_json_contains():
    original = JSONField.get_lookups()["contains"]
    dameng._patch_jsonfield_contains_lookup()
    try:
        yield
    finally:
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


def _type(key, name, categories):
    return CredentialType.objects.create(key=key, name=name, categories=categories, fields=[])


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


@pytest.mark.django_db
def test_network_category_keeps_multi_category_snmp_credentials(dameng_json_contains):
    snmp = _type("snmp", "SNMP", ["network", "storage"])
    _type("network_cli", "网络设备账户", ["network"])
    _type("ssh", "SSH", ["host", "network", "database", "middleware"])
    _type("sql", "用户名密码", ["host", "database", "middleware", "network"])
    _type("ipmi", "IPMI", ["host"])
    _type("decoy", "前缀", ["networking"])

    Credential.objects.create(credential_id="snmp-1", name="核心交换机", type=snmp, group_id=1, fields={})

    listed = set(Credential.objects.filter(type__categories__contains=["network"]).values_list("credential_id", flat=True))
    typed = set(CredentialType.objects.filter(categories__contains=["network"]).values_list("key", flat=True))

    assert listed == {"snmp-1"}
    assert typed == {"snmp", "network_cli", "ssh", "sql"}


@pytest.mark.django_db
def test_array_contains_is_order_independent_and_requires_every_element(dameng_json_contains):
    _type("snmp", "SNMP", ["network", "storage"])

    assert set(CredentialType.objects.filter(categories__contains=["storage", "network"]).values_list("key", flat=True)) == {"snmp"}
    assert not CredentialType.objects.filter(categories__contains=["network", "cloud"]).exists()


@pytest.mark.django_db
def test_scalar_and_single_element_list_match_the_same_array(dameng_json_contains):
    row = _type("teams", "teams", [7, 8])

    assert CredentialType.objects.filter(pk=row.pk, categories__contains=7).exists()
    assert CredentialType.objects.filter(pk=row.pk, categories__contains=[7]).exists()
    assert not CredentialType.objects.filter(pk=row.pk, categories__contains=9).exists()
    assert not CredentialType.objects.filter(pk=row.pk, categories__contains=[9]).exists()


@pytest.mark.django_db
def test_exact_object_contains_still_matches(dameng_json_contains):
    row = _type("obj", "obj", {"type": "instance", "values": [1]})

    assert CredentialType.objects.filter(pk=row.pk, categories__contains={"type": "instance", "values": [1]}).exists()


@pytest.mark.django_db
def test_network_page_lists_new_snmp_credentials_under_dameng_contains(dameng_json_contains):
    """凭据页场景：网络分类、全部类型、组织 Default。

    类型角标按 categories.includes 在前端计数。列表请求始终带 category=network，
    并由 query_credentials 走 type__categories__contains。
    """
    seed_builtin_types()
    owner, _created = Group.objects.get_or_create(name="Default", parent_id=0, defaults={"is_delete": False, "is_builtin": True})
    caller = SimpleNamespace(
        current_team=owner.id,
        group_list=[owner.id],
        is_superuser=False,
        username="credential-test",
        domain="domain.com",
    )
    create_credential(
        {"name": "核心交换机", "type": "snmp", "group_id": owner.id, "fields": {"version": "v2", "community": "public"}},
        caller,
    )
    create_credential(
        {"name": "汇聚交换机", "type": "snmp", "group_id": owner.id, "fields": {"version": "v2c", "community": "private"}},
        caller,
    )
    create_credential(
        {"name": "带外管理", "type": "ipmi", "group_id": owner.id, "fields": {"username": "admin", "password": "secret"}},
        caller,
    )

    types_in_network = [item for item in list_types() if "network" in item["categories"]]
    snmp_chip = next(item for item in types_in_network if item["key"] == "snmp")
    assert snmp_chip["credential_count"] == 2
    assert "ipmi" not in {item["key"] for item in types_in_network}

    page_filters = {
        "current_team": owner.id,
        "search": "",
        "category": "network",
        "type": None,
        "group_id": str(owner.id),
        "owner_scope": "manage",
    }
    names = [row.name for row in query_credentials(page_filters, actor=caller)]
    items, count = page_credentials(page_filters, actor=caller, page=1, page_size=20)
    assert names == ["核心交换机", "汇聚交换机"]
    assert count == 2
    assert [item["name"] for item in items] == ["核心交换机", "汇聚交换机"]

    snmp_only = dict(page_filters, type="snmp")
    assert [row.name for row in query_credentials(snmp_only, actor=caller)] == ["核心交换机", "汇聚交换机"]

    host_filters = dict(page_filters, category="host", type=None)
    assert [row.name for row in query_credentials(host_filters, actor=caller)] == ["带外管理"]
