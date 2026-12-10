"""OpsPilot 凭据类型种子：创建、重复执行、字段更新，以及非内置同键跳过。"""

import logging

import pytest
from django.core.management import call_command

from apps.opspilot.services.credential_type_seed import seed_opspilot_credential_types
from apps.system_mgmt.models.credential import CredentialType
from apps.system_mgmt.services.credential_builtin import BUILTIN_TYPES

pytestmark = pytest.mark.django_db

_SKIP_TEMPLATE = "event=opspilot_credential_type_skipped type_key=%s failed_stage=%s error_type=%s"
_KUBECONFIG_FIELDS = [
    {
        "id": "kubeconfig",
        "name": "Kubeconfig",
        "kind": "secret",
        "required": True,
        "widget": "textarea",
    },
]
_TLS_CLIENT_FIELDS = [
    {
        "id": "ca",
        "name": "CA 证书",
        "kind": "secret",
        "required": False,
        "widget": "textarea",
    },
    {
        "id": "cert",
        "name": "客户端证书",
        "kind": "secret",
        "required": False,
        "widget": "textarea",
    },
    {
        "id": "key",
        "name": "客户端私钥",
        "kind": "secret",
        "required": False,
        "widget": "textarea",
    },
]


_JENKINS_FIELDS = [
    {"id": "username", "name": "用户名", "kind": "string", "required": True},
    {"id": "password", "name": "密码", "kind": "secret", "required": True},
]


def test_system_catalog_does_not_own_opspilot_credential_types():
    assert "kubeconfig" not in BUILTIN_TYPES
    assert "tls_client" not in BUILTIN_TYPES
    assert "jenkins" not in BUILTIN_TYPES


def test_seed_creates_both_types_and_second_run_does_not_duplicate():
    seed_opspilot_credential_types()
    rows = {row.key: row for row in CredentialType.objects.filter(key__in=["kubeconfig", "tls_client", "jenkins"])}
    assert set(rows) == {"kubeconfig", "tls_client", "jenkins"}

    kubeconfig = rows["kubeconfig"]
    assert kubeconfig.is_builtin is True
    assert kubeconfig.name == "Kubeconfig"
    assert kubeconfig.categories == ["middleware"]
    assert kubeconfig.fields == _KUBECONFIG_FIELDS

    tls_client = rows["tls_client"]
    assert tls_client.is_builtin is True
    assert tls_client.name == "客户端证书"
    assert tls_client.categories == ["other"]
    assert tls_client.fields == _TLS_CLIENT_FIELDS

    jenkins = rows["jenkins"]
    assert jenkins.is_builtin is True
    assert jenkins.name == "Jenkins"
    assert jenkins.categories == ["middleware"]
    assert jenkins.fields == _JENKINS_FIELDS

    identities = (kubeconfig.id, tls_client.id, jenkins.id)
    seed_opspilot_credential_types()
    assert CredentialType.objects.filter(key__in=["kubeconfig", "tls_client", "jenkins"]).count() == 3
    kubeconfig.refresh_from_db()
    tls_client.refresh_from_db()
    jenkins.refresh_from_db()
    assert (kubeconfig.id, tls_client.id, jenkins.id) == identities
    assert kubeconfig.fields == _KUBECONFIG_FIELDS
    assert tls_client.fields == _TLS_CLIENT_FIELDS
    assert jenkins.fields == _JENKINS_FIELDS


def test_seed_updates_builtin_name_categories_and_fields():
    seed_opspilot_credential_types()
    row = CredentialType.objects.get(key="kubeconfig")
    row.name = "Renamed kubeconfig"
    row.categories = ["host"]
    row.fields = [{"id": "kubeconfig", "name": "Old", "kind": "secret", "required": False}]
    row.save(update_fields=["name", "categories", "fields"])

    seed_opspilot_credential_types()
    row.refresh_from_db()
    assert row.is_builtin is True
    assert row.name == "Kubeconfig"
    assert row.categories == ["middleware"]
    assert row.fields == _KUBECONFIG_FIELDS
    assert CredentialType.objects.filter(key="kubeconfig").count() == 1


def test_seed_leaves_non_builtin_key_unchanged(caplog):
    sentinel = "custom-kubeconfig-secret-must-not-appear-in-logs"
    custom_fields = [{"id": "note", "name": sentinel, "kind": "string"}]
    CredentialType.objects.create(
        key="kubeconfig",
        name=sentinel,
        is_builtin=False,
        categories=["host"],
        fields=custom_fields,
    )

    with caplog.at_level(logging.WARNING, logger="opspilot"):
        seed_opspilot_credential_types()

    row = CredentialType.objects.get(key="kubeconfig")
    assert row.is_builtin is False
    assert row.name == sentinel
    assert row.categories == ["host"]
    assert row.fields == custom_fields

    tls_client = CredentialType.objects.get(key="tls_client")
    assert tls_client.is_builtin is True
    assert tls_client.name == "客户端证书"
    assert tls_client.fields == _TLS_CLIENT_FIELDS

    records = [record for record in caplog.records if record.msg == _SKIP_TEMPLATE]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.WARNING
    assert record.args == ("kubeconfig", "seed_type", "type_key_occupied")
    assert record.getMessage() == ("event=opspilot_credential_type_skipped type_key=kubeconfig failed_stage=seed_type error_type=type_key_occupied")
    assert record.exc_info is None
    formatted = logging.Formatter().format(record)
    assert sentinel not in record.getMessage()
    assert sentinel not in formatted
    assert sentinel not in caplog.text


def test_management_command_writes_both_types():
    call_command("init_opspilot_credential_types")
    assert CredentialType.objects.filter(key="kubeconfig", is_builtin=True, name="Kubeconfig").exists()
    assert CredentialType.objects.filter(key="tls_client", is_builtin=True, name="客户端证书").exists()
    assert CredentialType.objects.filter(key="jenkins", is_builtin=True, name="Jenkins", categories=["middleware"]).exists()
    assert CredentialType.objects.filter(key__in=["kubeconfig", "tls_client", "jenkins"]).count() == 3
