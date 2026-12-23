import ssl
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from ldap3.core.exceptions import LDAPBindError, LDAPSocketOpenError

from apps.system_mgmt.models import (
    IntegrationInstance,
    IntegrationInstanceStatusChoices,
    LoginAuthBinding,
    LoginAuthBindingPlatformFieldChoices,
    LoginAuthBindingUnmatchedActionChoices,
    User,
)
from apps.system_mgmt.providers.builtin.ldap.adapters.client import build_connection_config
from apps.system_mgmt.providers.builtin.ldap.adapters.login_auth import LDAPLoginAuthAdapter
from apps.system_mgmt.providers.builtin.ldap.adapters.user_sync import LDAPUserSyncAdapter
from apps.system_mgmt.providers.builtin.ldap.manifest import PROVIDER_MANIFEST
from apps.system_mgmt.providers.common.ldap import LDAPSearchError, _build_tls
from apps.system_mgmt.providers.common.ldap import build_connection_config as build_ad_connection_config
from apps.system_mgmt.providers.runtime import CapabilityExecutionResult
from apps.system_mgmt.services.login_auth_binding_service import login_with_binding
from apps.system_mgmt.utils import login_log_utils

pytestmark = pytest.mark.unit

GENERIC_LOGIN_FAILURE = "LDAP authentication failed"


def _base_config(**overrides):
    config = {
        "connection_url": "ldap.example.com",
        "connection_mode": "ldaps",
        "verify_cert": True,
        "timeout": 10,
        "bind_dn": "cn=admin,dc=example,dc=com",
        "bind_password": "secret",
        "base_dn": "dc=example,dc=com",
        "login_auth_identity_field": "uid",
        "user_object_class": "inetOrgPerson",
    }
    config.update(overrides)
    return config


def _user_entry(**overrides):
    entry = {
        "uid": "alice",
        "cn": "Alice",
        "displayName": "Alice",
        "mail": "alice@example.com",
        "distinguishedName": "uid=alice,ou=people,dc=example,dc=com",
    }
    entry.update(overrides)
    return entry


def _source(business_config):
    return SimpleNamespace(business_config=business_config, field_mapping={})


def test_ldap_manifest_declares_login_and_sync_defaults():
    assert PROVIDER_MANIFEST.key == "ldap"
    assert {capability.key for capability in PROVIDER_MANIFEST.capabilities} == {"login_auth", "user_sync"}

    connection_fields = {field.key: field for group in PROVIDER_MANIFEST.instance_templates["base_connection"].groups for field in group.fields}
    assert connection_fields["connection_mode"].default == "ldaps"
    assert connection_fields["verify_cert"].default is True
    assert connection_fields["ca_cert"].secret is True

    login_capability = PROVIDER_MANIFEST.get_capability("login_auth")
    login_defaults = {field.key: field.default for field in login_capability.connection_template}
    assert login_defaults["user_object_class"] == "inetOrgPerson"
    assert login_defaults["login_auth_identity_field"] == "uid"
    assert PROVIDER_MANIFEST.business_templates["login_auth_form"].default_external_match_field == "uid"

    sync_fields = {field.key: field for group in PROVIDER_MANIFEST.business_templates["user_sync_form"].groups for field in group.fields}
    assert sync_fields["user_object_class"].default == "inetOrgPerson"
    assert sync_fields["user_filter"].default == "(uid=*)"
    assert sync_fields["organization_object_class"].default == "organizationalUnit"
    assert sync_fields["root_dns"].required is True


def test_ldap_connection_config_defaults_to_ldaps_and_cert_required():
    connection_config = build_connection_config(
        {
            "connection_url": "ldap.example.com",
            "bind_dn": "cn=admin,dc=example,dc=com",
            "bind_password": "secret",
            "base_dn": "dc=example,dc=com",
        }
    )
    assert connection_config.use_ssl is True
    assert connection_config.start_tls is False
    assert connection_config.verify_cert is True

    tls = _build_tls(connection_config)
    assert tls.validate == ssl.CERT_REQUIRED


def test_ldap_connection_modes_none_and_starttls():
    plain = build_connection_config(_base_config(connection_mode="none"))
    starttls = build_connection_config(_base_config(connection_mode="starttls"))

    assert plain.use_ssl is False
    assert plain.start_tls is False
    assert starttls.use_ssl is False
    assert starttls.start_tls is True
    assert starttls.verify_cert is True
    assert _build_tls(starttls).validate == ssl.CERT_REQUIRED


def test_ad_connection_config_keeps_legacy_ssl_defaults():
    connection_config = build_ad_connection_config(
        {
            "connection_url": "ad.example.com",
            "ssl_encryption": "ssl",
            "bind_dn": "CN=svc,DC=corp,DC=example,DC=com",
            "bind_password": "secret",
            "base_dn": "DC=corp,DC=example,DC=com",
        }
    )
    assert connection_config.use_ssl is True
    assert connection_config.start_tls is False
    assert connection_config.verify_cert is False
    assert _build_tls(connection_config).validate == ssl.CERT_NONE


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.bind_user_dn")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_login_auth_succeeds_with_uid(mock_search_login_user, mock_bind_user_dn):
    mock_search_login_user.return_value = _user_entry()

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="secret",
        binding=SimpleNamespace(external_field="uid"),
    )

    assert result.success is True
    assert result.payload["external_user"]["uid"] == "alice"
    mock_search_login_user.assert_called_once()
    assert mock_search_login_user.call_args.kwargs["search_base"] == "dc=example,dc=com"
    assert mock_search_login_user.call_args.kwargs["user_object_class"] == "inetOrgPerson"
    mock_bind_user_dn.assert_called_once()


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.bind_user_dn")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_login_uses_login_search_base_independently_of_sync_scope(mock_search_login_user, mock_bind_user_dn):
    mock_search_login_user.return_value = _user_entry()

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(login_search_base="dc=example,dc=com"),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="secret",
    )

    assert result.success is True
    assert mock_search_login_user.call_args.kwargs["search_base"] == "dc=example,dc=com"


def test_ldap_login_rejects_empty_password_with_generic_summary():
    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="",
    )

    assert result.success is False
    assert result.summary == GENERIC_LOGIN_FAILURE
    assert "dc=example" not in result.summary
    assert "uid=" not in result.summary


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_login_rejects_missing_user_without_directory_details(mock_search_login_user):
    mock_search_login_user.return_value = None

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="secret",
    )

    assert result.success is False
    assert result.summary == GENERIC_LOGIN_FAILURE
    assert "dc=example,dc=com" not in result.summary
    assert "(uid=" not in result.summary


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.bind_user_dn")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_login_rejects_wrong_password_without_directory_details(mock_search_login_user, mock_bind_user_dn):
    mock_search_login_user.return_value = _user_entry()
    mock_bind_user_dn.side_effect = LDAPBindError("invalidCredentials uid=alice,ou=people,dc=example,dc=com")

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="wrong-password",
    )

    assert result.success is False
    assert result.summary == GENERIC_LOGIN_FAILURE
    assert "uid=alice" not in result.summary
    assert "invalidCredentials" not in result.summary


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_login_rejects_multiple_matches_without_directory_details(mock_search_login_user):
    mock_search_login_user.side_effect = ValueError("Expected a single LDAP user for 'uid', got 2")

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="secret",
    )

    assert result.success is False
    assert result.summary == GENERIC_LOGIN_FAILURE
    assert "got 2" not in result.summary


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.login_auth.logger")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_login_user")
def test_ldap_authenticate_logs_unexpected_failure_without_raw_exception(mock_search_login_user, mock_logger):
    mock_search_login_user.side_effect = RuntimeError("ldap://private.example?bind_password=private-secret")

    result = LDAPLoginAuthAdapter.authenticate(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
        username="alice",
        password="secret",
    )

    assert result.success is False
    assert result.summary == GENERIC_LOGIN_FAILURE
    mock_logger.exception.assert_not_called()
    assert "private-secret" not in str(mock_logger.method_calls)
    assert "RuntimeError" in str(mock_logger.debug.call_args_list)


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_base_dn")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_root_dse")
def test_ldap_connection_test_succeeds(mock_probe_root_dse, mock_probe_base_dn):
    mock_probe_base_dn.return_value = [{"distinguishedName": "dc=example,dc=com"}]

    result = LDAPLoginAuthAdapter.test_connection(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
    )

    assert result.success is True
    mock_probe_root_dse.assert_called_once()
    mock_probe_base_dn.assert_called_once()


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_root_dse")
def test_ldap_connection_test_maps_connect_failure(mock_probe_root_dse):
    mock_probe_root_dse.side_effect = LDAPSocketOpenError("connection refused")

    result = LDAPLoginAuthAdapter.test_connection(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
    )

    assert result.success is False
    assert result.errors[0].code == "provider.request_failed"
    assert result.errors[0].detail == "LDAP connection request failed"


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_root_dse")
def test_ldap_connection_test_maps_bind_failure(mock_probe_root_dse):
    mock_probe_root_dse.side_effect = LDAPBindError("LDAP result 49: invalidCredentials")

    result = LDAPLoginAuthAdapter.test_connection(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
    )

    assert result.success is False
    assert result.errors[0].code == "provider.auth_failed"
    assert result.errors[0].detail == "LDAP bind rejected the configured credentials"


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_root_dse")
def test_ldap_connection_test_maps_certificate_failure(mock_probe_root_dse):
    mock_probe_root_dse.side_effect = ssl.SSLCertVerificationError("certificate verify failed")

    result = LDAPLoginAuthAdapter.test_connection(
        config=_base_config(),
        provider_key="ldap",
        capability_key="login_auth",
    )

    assert result.success is False
    assert result.errors[0].code == "provider.request_failed"
    assert result.errors[0].detail == "LDAP certificate verification failed"
    assert result.errors[0].field == "verify_cert"


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_base_dn")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.probe_root_dse")
def test_ldap_connection_test_maps_missing_base_dn(mock_probe_root_dse, mock_probe_base_dn):
    missing = "dc=missing,dc=example,dc=com"
    mock_probe_base_dn.side_effect = LDAPSearchError(missing, 32, description="noSuchObject")

    result = LDAPLoginAuthAdapter.test_connection(
        config=_base_config(base_dn=missing),
        provider_key="ldap",
        capability_key="login_auth",
    )

    assert result.success is False
    assert result.errors[0].code == "provider.invalid_config"
    assert result.errors[0].field == "base_dn"
    assert result.errors[0].detail == missing


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_entries")
def test_ldap_user_sync_builds_child_orgs_under_single_pull_dn(mock_search_entries):
    pull_dn = "ou=people,dc=example,dc=com"
    child_dn = "ou=dev,ou=people,dc=example,dc=com"
    mock_search_entries.side_effect = [
        [
            {
                "uid": "alice",
                "cn": "Alice",
                "mail": "alice@example.com",
                "distinguishedName": f"uid=alice,{child_dn}",
            }
        ],
        [
            {"distinguishedName": pull_dn},
            {"distinguishedName": child_dn},
        ],
    ]

    result = LDAPUserSyncAdapter.sync_users(
        config=_base_config(),
        provider_key="ldap",
        capability_key="user_sync",
        source=_source({"root_dns": [pull_dn]}),
    )

    assert result.success is True
    assert result.payload["local_root_scope_id"] == pull_dn
    assert result.payload["user_list"][0]["uid"] == "alice"
    assert result.payload["user_list"][0]["department_ids"] == [child_dn]
    assert result.payload["group_list"] == [{"id": child_dn, "name": "dev", "parent_id": pull_dn}]
    assert mock_search_entries.call_args_list[0].args[2] == "(&(objectClass=inetOrgPerson)(uid=*))"
    assert mock_search_entries.call_args_list[1].args[2] == "(objectClass=organizationalUnit)"


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_entries")
def test_ldap_user_sync_flat_directory_assigns_users_to_pull_root(mock_search_entries):
    pull_dn = "ou=people,dc=example,dc=com"
    mock_search_entries.side_effect = [
        [
            {
                "uid": "alice",
                "cn": "Alice",
                "distinguishedName": f"uid=alice,{pull_dn}",
            }
        ],
        [{"distinguishedName": pull_dn}],
    ]

    result = LDAPUserSyncAdapter.sync_users(
        config=_base_config(),
        provider_key="ldap",
        capability_key="user_sync",
        source=_source({"root_dns": pull_dn}),
    )

    assert result.success is True
    assert result.payload["user_list"][0]["department_ids"] == [pull_dn]
    assert result.payload["group_list"] == []
    assert result.payload["local_root_scope_id"] == pull_dn


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_entries")
def test_ldap_user_sync_deduplicates_overlapping_root_dns(mock_search_entries):
    parent = "ou=people,dc=example,dc=com"
    child = "ou=dev,ou=people,dc=example,dc=com"
    mock_search_entries.side_effect = [
        [
            {
                "uid": "alice",
                "cn": "Alice",
                "distinguishedName": f"uid=alice,{child}",
            },
            {
                "uid": "alice",
                "cn": "Alice",
                "distinguishedName": f"uid=alice,{child}",
            },
        ],
        [{"distinguishedName": parent}, {"distinguishedName": child}],
    ]

    result = LDAPUserSyncAdapter.sync_users(
        config=_base_config(),
        provider_key="ldap",
        capability_key="user_sync",
        source=_source({"root_dns": [parent, child]}),
    )

    assert result.success is True
    assert result.payload["local_root_scope_id"] == parent
    assert len(result.payload["user_list"]) == 1
    assert mock_search_entries.call_count == 2


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_entries")
def test_ldap_user_sync_search_failure_returns_failed_result(mock_search_entries):
    mock_search_entries.side_effect = LDAPSearchError("ou=people,dc=example,dc=com", 32, description="noSuchObject")

    result = LDAPUserSyncAdapter.sync_users(
        config=_base_config(),
        provider_key="ldap",
        capability_key="user_sync",
        source=_source({"root_dns": ["ou=people,dc=example,dc=com"]}),
    )

    assert result.success is False
    assert result.payload == {}
    assert result.errors[0].code == "provider.invalid_config"


@patch("apps.system_mgmt.providers.builtin.ldap.adapters.user_sync.logger")
@patch("apps.system_mgmt.providers.builtin.ldap.adapters.client.search_entries")
def test_ldap_user_sync_logs_failure_without_raw_exception(mock_search_entries, mock_logger):
    mock_search_entries.side_effect = RuntimeError("ldap://private.example?bind_password=private-secret")

    result = LDAPUserSyncAdapter.sync_users(
        config=_base_config(),
        provider_key="ldap",
        capability_key="user_sync",
        source=_source({"root_dns": ["ou=people,dc=example,dc=com"]}),
    )

    assert result.success is False
    mock_logger.exception.assert_not_called()
    assert "private-secret" not in str(mock_logger.method_calls)
    assert "RuntimeError" in str(mock_logger.debug.call_args_list)


def test_ldap_login_method_label():
    assert login_log_utils.format_login_method_display("ldap", False) == "通用 LDAP"


@pytest.mark.django_db
@patch("apps.system_mgmt.nats.login.get_user_login_token")
@patch("apps.system_mgmt.services.login_auth_binding_service.RuntimeApplicationService.execute")
def test_ldap_unmatched_deny_does_not_create_user(mock_execute, mock_get_token):
    instance = IntegrationInstance.objects.create(
        name="Generic LDAP",
        provider_key="ldap",
        config=_base_config(login_search_base="dc=example,dc=com"),
        status=IntegrationInstanceStatusChoices.READY,
        capability_status={"login_auth": IntegrationInstanceStatusChoices.READY},
        enabled=True,
    )
    binding = LoginAuthBinding.objects.create(
        name="ldap login",
        integration_instance=instance,
        enabled=True,
        external_field="uid",
        platform_field=LoginAuthBindingPlatformFieldChoices.USERNAME,
        unmatched_user_action=LoginAuthBindingUnmatchedActionChoices.DENY,
    )
    mock_execute.return_value = CapabilityExecutionResult.success_result(
        "ok",
        payload={"external_user": {"uid": "alice"}},
    )

    result = login_with_binding(binding.id, username="alice", password="secret")

    assert result["result"] is False
    assert not User.objects.filter(username="alice").exists()
    mock_get_token.assert_not_called()
