"""Dameng JSONField __contains must keep array-element containment.

PostgreSQL ``@>`` treats ``["network"]`` as "array contains this element".
The Dameng lookup stores JSON as text and must match the same rows, including
multi-element arrays such as SNMP categories ``["network", "storage"]``.
"""

from types import SimpleNamespace

import pytest
from django.db.models.fields.json import JSONField

from apps.core.db_patches import dameng
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.credential import Credential, CredentialType
from apps.system_mgmt.services.credential_service import create_credential, list_types, page_credentials, query_credentials, seed_builtin_types

pytestmark = pytest.mark.django_db


@pytest.fixture
def dameng_json_contains():
    original = JSONField.get_lookups()["contains"]
    dameng._patch_jsonfield_contains_lookup()
    try:
        yield
    finally:
        JSONField.register_lookup(original)


def _type(key, name, categories):
    return CredentialType.objects.create(key=key, name=name, categories=categories, fields=[])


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


def test_array_contains_is_order_independent_and_requires_every_element(dameng_json_contains):
    _type("snmp", "SNMP", ["network", "storage"])

    assert set(CredentialType.objects.filter(categories__contains=["storage", "network"]).values_list("key", flat=True)) == {"snmp"}
    assert not CredentialType.objects.filter(categories__contains=["network", "cloud"]).exists()


def test_scalar_and_single_element_list_match_the_same_array(dameng_json_contains):
    row = _type("teams", "teams", [7, 8])

    assert CredentialType.objects.filter(pk=row.pk, categories__contains=7).exists()
    assert CredentialType.objects.filter(pk=row.pk, categories__contains=[7]).exists()
    assert not CredentialType.objects.filter(pk=row.pk, categories__contains=9).exists()
    assert not CredentialType.objects.filter(pk=row.pk, categories__contains=[9]).exists()


def test_exact_object_contains_still_matches(dameng_json_contains):
    row = _type("obj", "obj", {"type": "instance", "values": [1]})

    assert CredentialType.objects.filter(pk=row.pk, categories__contains={"type": "instance", "values": [1]}).exists()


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
