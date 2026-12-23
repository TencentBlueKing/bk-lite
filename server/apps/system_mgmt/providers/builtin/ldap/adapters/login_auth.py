from ldap3.core.exceptions import LDAPBindError

from apps.system_mgmt.providers.base import BaseLoginAuthAdapter
from apps.system_mgmt.providers.log import logger
from apps.system_mgmt.providers.runtime import CapabilityExecutionResult

from . import client

GENERIC_LOGIN_FAILURE = "LDAP authentication failed"


class LDAPLoginAuthAdapter(BaseLoginAuthAdapter):
    capability_key = "login_auth"
    DEFAULT_IDENTITY_FIELD = "uid"
    DEFAULT_USER_OBJECT_CLASS = "inetOrgPerson"

    @classmethod
    def test_connection(cls, config: dict, provider_key: str, capability_key: str, **kwargs):
        result = client.test_ldap_connection(config, require_base_dn=True)
        if result.success:
            return CapabilityExecutionResult.success_result("LDAP login capability is ready")
        return result

    @classmethod
    def authenticate(cls, config: dict, provider_key: str, capability_key: str, **kwargs):
        username = str(kwargs.get("username") or "").strip()
        password = kwargs.get("password") or ""
        if not username or not password:
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.auth_failed",
                field="username" if not username else "password",
            )

        identity_field = str((config or {}).get("login_auth_identity_field") or cls.DEFAULT_IDENTITY_FIELD).strip()
        identity_field = identity_field or cls.DEFAULT_IDENTITY_FIELD
        if not client.is_valid_attribute_name(identity_field):
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.invalid_config",
                field="login_auth_identity_field",
            )

        user_object_class = str((config or {}).get("user_object_class") or cls.DEFAULT_USER_OBJECT_CLASS).strip()
        user_object_class = user_object_class or cls.DEFAULT_USER_OBJECT_CLASS
        if not client.is_valid_attribute_name(user_object_class):
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.invalid_config",
                field="user_object_class",
            )

        search_base = client.resolve_login_search_base(config)
        binding = kwargs.get("binding")
        external_match_field = str(getattr(binding, "external_field", "") or "").strip()
        attributes = list(
            dict.fromkeys(
                attribute
                for attribute in [identity_field, external_match_field, "uid", "cn", "displayName", "mail", "distinguishedName"]
                if attribute
            )
        )

        try:
            connection_config = client.build_connection_config(config)
            if not search_base:
                return CapabilityExecutionResult.failed_result(
                    GENERIC_LOGIN_FAILURE,
                    code="provider.invalid_config",
                    field="base_dn",
                )
            user = client.search_login_user(
                connection_config,
                identity_field,
                username,
                attributes,
                search_base=search_base,
                user_object_class=user_object_class,
            )
            if not user:
                return CapabilityExecutionResult.failed_result(
                    GENERIC_LOGIN_FAILURE,
                    code="provider.auth_failed",
                    field=identity_field,
                )

            distinguished_name = client.get_ldap_scalar(user.get("distinguishedName"))
            if not distinguished_name:
                return CapabilityExecutionResult.failed_result(
                    GENERIC_LOGIN_FAILURE,
                    code="provider.auth_failed",
                    field="distinguishedName",
                )

            client.bind_user_dn(connection_config, distinguished_name, password)
        except ValueError:
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.auth_failed",
                field=identity_field,
            )
        except LDAPBindError:
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.auth_failed",
                field=identity_field,
            )
        except Exception as error:
            logger.debug("LDAP authenticate failed: error_type=%s", type(error).__name__)
            return CapabilityExecutionResult.failed_result(
                GENERIC_LOGIN_FAILURE,
                code="provider.auth_failed",
                field=identity_field,
            )

        uid = client.get_ldap_scalar(user.get("uid")) or username
        external_user = {
            "uid": uid,
            "cn": client.get_ldap_scalar(user.get("cn")),
            "name": client.get_ldap_scalar(user.get("displayName")) or client.get_ldap_scalar(user.get("cn")) or uid,
            "email": client.get_ldap_scalar(user.get("mail")),
            "mobile": client.get_ldap_scalar(user.get("mobile")) or client.get_ldap_scalar(user.get("telephoneNumber")),
            "distinguishedName": distinguished_name,
        }
        if external_match_field:
            external_user[external_match_field] = client.get_ldap_scalar(user.get(external_match_field)) or uid

        return CapabilityExecutionResult.success_result(
            "LDAP login authenticated",
            payload={"external_user": external_user},
        )
