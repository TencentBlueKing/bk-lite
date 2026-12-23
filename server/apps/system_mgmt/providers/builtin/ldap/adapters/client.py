"""本包厂商请求层：LDAP bind/search 与连接失败映射。能力模块经本模块访问目录，不要再抄一份。"""

import re
import ssl

from ldap3.core.exceptions import LDAPBindError, LDAPException, LDAPSocketOpenError
from ldap3.utils.conv import escape_filter_chars

from apps.system_mgmt.providers.common.ldap import (
    LDAPConnectionConfig,
    LDAPSearchError,
    bind_user_dn,
    get_ldap_scalar,
    probe_base_dn,
    probe_root_dse,
    search_entries,
    search_single_user,
)
from apps.system_mgmt.providers.runtime import CapabilityExecutionResult

# 能力模块通过本模块访问目录，避免再直接依赖 common.ldap。
_CLIENT_EXPORTS = (bind_user_dn, get_ldap_scalar, search_entries)

LDAP_NO_SUCH_OBJECT = 32
LDAP_REFERRAL = 10
LDAP_INVALID_DN_SYNTAX = 34
LDAP_ATTRIBUTE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]*$")
CONNECTION_MODES = {"none", "ldaps", "starttls"}


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def build_connection_config(config: dict | None, *, require_base_dn: bool = True) -> LDAPConnectionConfig:
    raw = config or {}
    base_dn = str(raw.get("base_dn") or "").strip()
    if require_base_dn and not base_dn:
        raise ValueError("LDAP base_dn is required but missing")

    connection_mode = str(raw.get("connection_mode") or "ldaps").strip().lower() or "ldaps"
    if connection_mode not in CONNECTION_MODES:
        raise ValueError("LDAP connection_mode is invalid")

    encrypted = connection_mode in {"ldaps", "starttls"}
    return LDAPConnectionConfig(
        connection_url=str(raw.get("connection_url") or ""),
        use_ssl=connection_mode == "ldaps",
        timeout=int(raw.get("timeout") or 10),
        bind_dn=str(raw.get("bind_dn") or ""),
        bind_password=str(raw.get("bind_password") or ""),
        base_dn=base_dn,
        start_tls=connection_mode == "starttls",
        verify_cert=_as_bool(raw.get("verify_cert"), default=encrypted),
        ca_cert=str(raw.get("ca_cert") or "").strip(),
    )


def resolve_login_search_base(config: dict | None) -> str:
    raw = config or {}
    return str(raw.get("login_search_base") or raw.get("base_dn") or "").strip()


def is_valid_attribute_name(value: str) -> bool:
    return bool(LDAP_ATTRIBUTE_NAME.fullmatch(str(value or "").strip()))


def escape_ldap_filter_value(value: str) -> str:
    return escape_filter_chars(str(value or ""))


def search_login_user(
    connection_config: LDAPConnectionConfig,
    identity_field: str,
    identity_value: str,
    attributes: list[str] | None = None,
    *,
    search_base: str,
    user_object_class: str,
) -> dict | None:
    return search_single_user(
        connection_config,
        identity_field,
        escape_ldap_filter_value(identity_value),
        attributes,
        search_base=search_base,
        user_object_class=user_object_class,
    )


def _build_ldap_search_failure(error: LDAPSearchError, *, field: str) -> CapabilityExecutionResult:
    search_base = error.search_base
    missing_base = error.result_code in {LDAP_NO_SUCH_OBJECT, LDAP_REFERRAL, LDAP_INVALID_DN_SYNTAX}
    if missing_base:
        return CapabilityExecutionResult.failed_result(
            "LDAP search base was not found",
            code="provider.invalid_config",
            field=field,
            detail=search_base,
            external_code=str(error.result_code),
        )
    return CapabilityExecutionResult.failed_result(
        "LDAP user sync request failed",
        code="provider.request_failed",
        field=field,
        detail=search_base,
        external_code=str(error.result_code),
    )


def _get_ldap_result_code(error: Exception) -> str:
    match = re.search(r"(?:ldap\s+)?result\s+(\d+)|-\s*(\d+)(?:\s*-|$)", str(error), re.IGNORECASE)
    if match is None:
        return ""
    return match.group(1) or match.group(2) or ""


def _is_certificate_error(error: Exception) -> bool:
    if isinstance(error, ssl.SSLError):
        return True
    text = str(error).lower()
    markers = (
        "certificate verify failed",
        "certificate_verify_failed",
        "sslcertverificationerror",
        "certificate verify",
        "unable to get local issuer certificate",
    )
    return any(marker in text for marker in markers)


def _build_ldap_connection_failure(error: Exception) -> CapabilityExecutionResult:
    if isinstance(error, LDAPBindError):
        return CapabilityExecutionResult.failed_result(
            "LDAP connection credentials were rejected",
            code="provider.auth_failed",
            detail="LDAP bind rejected the configured credentials",
            external_code=_get_ldap_result_code(error),
        )
    if _is_certificate_error(error):
        return CapabilityExecutionResult.failed_result(
            "LDAP certificate verification failed",
            code="provider.request_failed",
            detail="LDAP certificate verification failed",
            field="verify_cert",
        )
    if isinstance(error, (LDAPSocketOpenError, LDAPException, OSError, TimeoutError)):
        return CapabilityExecutionResult.failed_result(
            "LDAP connection test failed",
            code="provider.request_failed",
            detail="LDAP connection request failed",
        )
    return CapabilityExecutionResult.failed_result(
        "LDAP connection test failed",
        code="provider.request_failed",
        detail="LDAP connection request failed",
    )


def test_ldap_connection(config: dict, *, require_base_dn: bool = True) -> CapabilityExecutionResult:
    try:
        connection_config = build_connection_config(config, require_base_dn=require_base_dn)
        if not all(
            [
                connection_config.connection_url,
                connection_config.bind_dn,
                connection_config.bind_password,
            ]
        ):
            return CapabilityExecutionResult.failed_result(
                "LDAP connection configuration is incomplete",
                code="provider.invalid_config",
            )
        probe_root_dse(connection_config)
        if require_base_dn:
            probe_base_dn(connection_config, connection_config.base_dn)
    except LDAPSearchError as error:
        return _build_ldap_search_failure(error, field="base_dn")
    except ssl.SSLError as error:
        return _build_ldap_connection_failure(error)
    except ValueError:
        return CapabilityExecutionResult.failed_result(
            "LDAP connection configuration is incomplete",
            code="provider.invalid_config",
            field="base_dn",
        )
    except Exception as error:
        return _build_ldap_connection_failure(error)
    return CapabilityExecutionResult.success_result("LDAP connection is ready")
