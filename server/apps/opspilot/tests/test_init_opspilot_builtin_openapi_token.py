import hashlib
import hmac
import logging
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from apps.core.openapi.opspilot_builtin_scope import OPSPILOT_BUILTIN_SYSTEM_ID, OPSPILOT_BUILTIN_TOKEN_NAME, opspilot_builtin_scope
from apps.opspilot.services.builtin_openapi_token import derive_builtin_secret, sync_builtin_openapi_token
from apps.system_mgmt.models import SystemAPIToken

_CREATED_LOG = "event=opspilot_builtin_token_created system_id=%s token_id=%s"
_UPDATED_LOG = "event=opspilot_builtin_token_updated system_id=%s token_id=%s"
_SECRET_KEY = "cursor-cloud-dev"
_OTHER_SECRET_KEY = "cursor-cloud-dev-rotated"
_TRACES = {"GET apm/traces", "GET apm/traces/detail"}


def _derived(secret_key=_SECRET_KEY):
    digest = hmac.new(secret_key.encode("utf-8"), OPSPILOT_BUILTIN_TOKEN_NAME.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"bksys_{digest}"


def _hash(secret):
    return "sha256$" + hashlib.sha256(secret.encode()).hexdigest()


def _run():
    stdout = StringIO()
    call_command("init_opspilot_builtin_openapi_token", stdout=stdout)
    return stdout.getvalue()


@pytest.mark.django_db
@override_settings(SECRET_KEY=_SECRET_KEY)
def test_command_creates_hash_and_scope_without_printing_secret(caplog):
    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        output = _run()

    secret = _derived()
    assert output == "created\n"
    assert secret not in output
    row = SystemAPIToken.objects.get()
    assert row.system_id == OPSPILOT_BUILTIN_SYSTEM_ID
    assert row.name == OPSPILOT_BUILTIN_TOKEN_NAME
    assert row.secret_hash == _hash(secret)
    assert secret not in row.secret_hash
    assert row.scope == opspilot_builtin_scope()
    assert {key for key in row.scope["endpoints"] if " apm/" in key} == _TRACES
    assert "GET monitor/metrics/trend" not in row.scope["endpoints"]
    assert "GET monitor/metrics/history" in row.scope["endpoints"]
    assert row.enabled is True
    assert row.expires_at is None
    assert row.created_by == "system"
    assert SystemAPIToken.find_live_by_secret(secret).pk == row.pk
    created = [record for record in caplog.records if record.msg == _CREATED_LOG]
    assert len(created) == 1
    assert created[0].args == (OPSPILOT_BUILTIN_SYSTEM_ID, row.pk)
    assert secret not in caplog.text
    assert secret not in created[0].getMessage()


@pytest.mark.django_db
@override_settings(SECRET_KEY=_SECRET_KEY)
def test_repeat_rotates_secret_and_keeps_custom_scope_enabled_and_creator(caplog):
    secret = _derived()
    row = SystemAPIToken.objects.create(
        system_id=OPSPILOT_BUILTIN_SYSTEM_ID,
        name=OPSPILOT_BUILTIN_TOKEN_NAME,
        secret_hash=_hash("bksys_" + "ab" * 32),
        scope={"mode": "allowlist", "endpoints": ["GET cmdb/instances", "GET monitor/metrics/trend"]},
        enabled=False,
        expires_at=timezone.now() + timedelta(days=1),
        created_by="admin",
        created_by_domain="kept.example",
    )

    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        output = _run()

    row.refresh_from_db()
    assert output == "updated\n"
    assert secret not in output
    assert row.secret_hash == _hash(secret)
    assert row.scope == {"mode": "allowlist", "endpoints": ["GET cmdb/instances", "GET monitor/metrics/trend"]}
    assert row.enabled is False
    assert row.expires_at is not None
    assert row.created_by == "admin"
    assert row.created_by_domain == "kept.example"
    assert SystemAPIToken.objects.count() == 1
    updated = [record for record in caplog.records if record.msg == _UPDATED_LOG]
    assert len(updated) == 1
    assert secret not in caplog.text
    sync_builtin_openapi_token(upgrade_trace_scope=True)
    assert SystemAPIToken.objects.get(pk=row.pk).scope == row.scope


@pytest.mark.django_db
@override_settings(SECRET_KEY=_SECRET_KEY)
def test_trace_upgrade_requires_explicit_opt_in_and_exact_previous_default():
    _run()
    row = SystemAPIToken.objects.get()
    current = row.scope
    previous = {"mode": "allowlist", "endpoints": [key for key in current["endpoints"] if key not in _TRACES]}
    assert previous != current
    row.scope = previous
    row.save(update_fields=["scope"])
    _run()
    row.refresh_from_db()
    assert row.scope == previous
    for _ in range(2):
        sync_builtin_openapi_token(upgrade_trace_scope=True)
        row.refresh_from_db()
        assert row.scope == current


@pytest.mark.django_db
@override_settings(SECRET_KEY=_SECRET_KEY)
def test_other_name_under_same_system_id_is_left_alone():
    other = SystemAPIToken.objects.create(
        system_id=OPSPILOT_BUILTIN_SYSTEM_ID,
        name="manual",
        secret_hash=_hash("bksys_" + "cd" * 32),
        scope={"mode": "all"},
        enabled=True,
        created_by="admin",
    )
    original = (other.secret_hash, other.scope, other.enabled, other.created_by)

    assert _run() == "created\n"

    other.refresh_from_db()
    assert (other.secret_hash, other.scope, other.enabled, other.created_by) == original
    assert SystemAPIToken.objects.filter(name=OPSPILOT_BUILTIN_TOKEN_NAME).count() == 1


@pytest.mark.django_db
@override_settings(SECRET_KEY=_OTHER_SECRET_KEY)
def test_secret_key_change_rewrites_hash():
    with override_settings(SECRET_KEY=_SECRET_KEY):
        assert _run() == "created\n"
        first = SystemAPIToken.objects.get().secret_hash
    assert _run() == "updated\n"
    row = SystemAPIToken.objects.get()
    assert row.secret_hash == _hash(_derived(_OTHER_SECRET_KEY))
    assert row.secret_hash != first
    assert derive_builtin_secret(_OTHER_SECRET_KEY) not in row.secret_hash


@pytest.mark.django_db
@override_settings(SECRET_KEY="")
def test_empty_secret_key_rejects_without_writing(caplog):
    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        with pytest.raises(CommandError, match="SECRET_KEY 为空"):
            _run()
    assert "bksys_" not in caplog.text
