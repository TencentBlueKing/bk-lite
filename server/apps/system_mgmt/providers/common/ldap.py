import ssl
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

LDAP_SUCCESS = 0


class LDAPSearchError(Exception):
    """LDAP search completed with a non-success result code.

    The exception message is sanitized: it does not include the directory's
    diagnostic text, bind DN, or credentials.
    """

    def __init__(self, search_base: str, result_code: int, description: str = "", matched_dn: str = ""):
        self.search_base = search_base
        self.result_code = result_code
        self.description = description
        self.matched_dn = matched_dn
        super().__init__(f"LDAP search failed result={result_code}")


def _ensure_ldap_search_success(connection, search_base: str) -> None:
    result = getattr(connection, "result", None) or {}
    raw_code = result.get("result")
    try:
        result_code = int(raw_code) if raw_code is not None else LDAP_SUCCESS
    except (TypeError, ValueError):
        result_code = LDAP_SUCCESS
    if result_code == LDAP_SUCCESS:
        return
    raise LDAPSearchError(
        search_base=str(search_base or ""),
        result_code=result_code,
        description=str(result.get("description") or ""),
        matched_dn=str(result.get("dn") or ""),
    )


def _execute_ldap_search(connection, current_search_base: str, **search_kwargs: Any) -> None:
    try:
        connection.search(**search_kwargs)
    except Exception:
        _ensure_ldap_search_success(connection, current_search_base)
        raise
    _ensure_ldap_search_success(connection, current_search_base)


@dataclass(slots=True)
class LDAPConnectionConfig:
    connection_url: str
    use_ssl: bool
    timeout: int
    bind_dn: str
    bind_password: str
    base_dn: str
    start_tls: bool = False
    verify_cert: bool = False
    ca_cert: str = ""


def build_connection_config(config: dict[str, Any] | None, *, require_base_dn: bool = True) -> LDAPConnectionConfig:
    raw = config or {}
    base_dn = str(raw.get("base_dn") or "").strip()
    if require_base_dn and not base_dn:
        raise ValueError("AD login_auth.base_dn is required but missing; " "configure it on the IntegrationInstance login_auth connection template.")
    return LDAPConnectionConfig(
        connection_url=str(raw.get("connection_url") or ""),
        use_ssl=str(raw.get("ssl_encryption") or "").lower() in {"ssl", "ldaps", "true", "1"},
        timeout=int(raw.get("timeout") or 10),
        bind_dn=str(raw.get("bind_dn") or ""),
        bind_password=str(raw.get("bind_password") or ""),
        base_dn=base_dn,
    )


def _load_ldap3():
    from ldap3 import ALL, BASE, SIMPLE, SUBTREE, Connection, Server, Tls

    return ALL, BASE, SIMPLE, SUBTREE, Connection, Server, Tls


def _connection_uses_tls(connection_config: LDAPConnectionConfig) -> bool:
    return bool(connection_config.use_ssl or connection_config.start_tls)


def _build_tls(connection_config: LDAPConnectionConfig):
    if not _connection_uses_tls(connection_config):
        return None
    *_, tls_cls = _load_ldap3()
    validate = ssl.CERT_REQUIRED if connection_config.verify_cert else ssl.CERT_NONE
    ca_cert = str(connection_config.ca_cert or "").strip()
    tls_kwargs = {"validate": validate, "version": ssl.PROTOCOL_TLS_CLIENT}
    if ca_cert:
        tls_kwargs["ca_certs_data"] = ca_cert
    return tls_cls(**tls_kwargs)


def _build_server(connection_config: LDAPConnectionConfig):
    all_info, _, _, _, _, server_cls, _ = _load_ldap3()
    server_host, server_port = resolve_ldap_server_target(
        connection_config.connection_url,
        use_ssl=connection_config.use_ssl,
    )
    server_kwargs = {
        "port": server_port,
        "get_info": all_info,
        "use_ssl": connection_config.use_ssl,
    }
    tls = _build_tls(connection_config)
    if tls is not None:
        server_kwargs["tls"] = tls
    return server_cls(server_host, **server_kwargs)


def _bind_connection(connection, connection_config: LDAPConnectionConfig) -> None:
    if connection_config.start_tls:
        connection.open()
        if not connection.start_tls():
            raise RuntimeError("LDAP StartTLS negotiation failed")
        if not connection.bind():
            from ldap3.core.exceptions import LDAPBindError

            raise LDAPBindError("LDAP bind failed")
        return
    if not connection.bind():
        from ldap3.core.exceptions import LDAPBindError

        raise LDAPBindError("LDAP bind failed")


def resolve_ldap_server_target(connection_url: str, *, use_ssl: bool) -> tuple[str, int]:
    raw = str(connection_url or "").strip()
    if not raw:
        return "", 636 if use_ssl else 389

    if "://" in raw:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip()
        port = parsed.port or (636 if parsed.scheme == "ldaps" or use_ssl else 389)
        return host, port

    if ":" in raw and raw.count(":") == 1:
        host, port_text = raw.split(":", 1)
        if port_text.isdigit():
            return host.strip(), int(port_text)

    return raw, 636 if use_ssl else 389


def create_service_connection(connection_config: LDAPConnectionConfig):
    _, _, simple_auth, _, connection_cls, _, _ = _load_ldap3()
    server = _build_server(connection_config)
    use_manual_bind = bool(connection_config.start_tls)
    connection = connection_cls(
        server,
        user=connection_config.bind_dn,
        password=connection_config.bind_password,
        authentication=simple_auth,
        auto_bind=not use_manual_bind,
        auto_referrals=False,
        receive_timeout=connection_config.timeout,
    )
    if use_manual_bind:
        _bind_connection(connection, connection_config)
    return connection


def get_ldap_scalar(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, (list, tuple)):
        if not value:
            return default
        return get_ldap_scalar(value[0], default=default)
    return str(value).strip()


def _fill_distinguished_name(normalized: dict[str, Any], entry_dn: str) -> dict[str, Any]:
    # OpenLDAP 不把 DN 当普通属性返回；请求 distinguishedName 时经常得到空列表。
    if entry_dn and not get_ldap_scalar(normalized.get("distinguishedName")):
        normalized["distinguishedName"] = entry_dn
    return normalized


def normalize_ldap_entry(entry: dict[str, Any]) -> dict[str, Any]:
    if hasattr(entry, "entry_attributes_as_dict"):
        normalized = dict(entry.entry_attributes_as_dict)
        return _fill_distinguished_name(normalized, str(getattr(entry, "entry_dn", "") or ""))

    attributes = dict(entry.get("attributes") or {})
    normalized = {key: value for key, value in attributes.items()}
    return _fill_distinguished_name(normalized, str(entry.get("dn") or ""))


def normalize_dn(value: str) -> str:
    parts = [segment.strip().lower() for segment in str(value or "").split(",") if segment.strip()]
    return ",".join(parts)


def is_sub_dn(child_dn: str, base_dn: str) -> bool:
    normalized_child = normalize_dn(child_dn)
    normalized_base = normalize_dn(base_dn)
    if not normalized_child or not normalized_base:
        return False
    return normalized_child == normalized_base or normalized_child.endswith(f",{normalized_base}")


def search_entries(
    connection_config: LDAPConnectionConfig,
    search_base: str,
    search_filter: str,
    attributes: list[str] | None = None,
    *,
    search_scope=None,
    paged_size: int | None = None,
) -> list[dict[str, Any]]:
    _, base_scope, _, subtree_scope, _, _, _ = _load_ldap3()
    connection = create_service_connection(connection_config)
    if paged_size:
        results: list[dict[str, Any]] = []
        page_cookie = None
        while True:
            _execute_ldap_search(
                connection,
                search_base,
                search_base=search_base,
                search_filter=search_filter,
                search_scope=search_scope or subtree_scope,
                attributes=attributes or [],
                paged_size=paged_size,
                paged_cookie=page_cookie,
            )
            results.extend(normalize_ldap_entry(entry) for entry in connection.entries)
            controls = connection.result.get("controls", {})
            page_control = controls.get("1.2.840.113556.1.4.319", {}).get("value", {})
            page_cookie = page_control.get("cookie")
            if not page_cookie:
                break
        return results

    _execute_ldap_search(
        connection,
        search_base,
        search_base=search_base,
        search_filter=search_filter,
        search_scope=search_scope or subtree_scope,
        attributes=attributes or [],
    )
    return [normalize_ldap_entry(entry) for entry in connection.entries]


def search_single_user(
    connection_config: LDAPConnectionConfig,
    identity_field: str,
    identity_value: str,
    attributes: list[str] | None = None,
    *,
    search_base: str | None = None,
    user_object_class: str | None = None,
) -> dict[str, Any] | None:
    if user_object_class:
        search_filter = f"(&(objectClass={user_object_class})({identity_field}={identity_value}))"
    else:
        search_filter = f"(&(|(objectClass=user)(objectClass=person))({identity_field}={identity_value}))"
    results = search_entries(
        connection_config,
        search_base or connection_config.base_dn,
        search_filter,
        attributes,
    )
    if len(results) == 1:
        return results[0]
    if len(results) == 0:
        return None
    raise ValueError(f"Expected a single LDAP user for '{identity_field}', got {len(results)}")


def bind_user_dn(connection_config: LDAPConnectionConfig, user_dn: str, password: str) -> None:
    _, _, simple_auth, _, connection_cls, _, _ = _load_ldap3()
    server = _build_server(connection_config)
    use_manual_bind = bool(connection_config.start_tls)
    connection = connection_cls(
        server,
        user=user_dn,
        password=password,
        authentication=simple_auth,
        auto_bind=not use_manual_bind,
        receive_timeout=connection_config.timeout,
    )
    if use_manual_bind:
        _bind_connection(connection, connection_config)


def probe_base_dn(connection_config: LDAPConnectionConfig, base_dn: str) -> list[dict[str, Any]]:
    _, base_scope, _, _, _, _, _ = _load_ldap3()
    return search_entries(
        connection_config,
        base_dn,
        "(objectClass=*)",
        ["distinguishedName"],
        search_scope=base_scope,
    )


def probe_root_dse(connection_config: LDAPConnectionConfig) -> dict[str, Any]:
    _, base_scope, _, _, _, _, _ = _load_ldap3()
    results = search_entries(
        connection_config,
        "",
        "(objectClass=*)",
        ["*", "+"],
        search_scope=base_scope,
    )
    return results[0] if results else {}
