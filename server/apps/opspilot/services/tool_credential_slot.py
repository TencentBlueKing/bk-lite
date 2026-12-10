"""工具配置上的一个凭据槽。

槽只有手填和仓库引用两种。仓库槽保存凭据编号、绑定时的名称，以及配置者的用户名、域和组织。
手填槽不保存这些内容。配置里没有来源时按手填读取。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

MANUAL = "manual"
VAULT = "vault"

SQL = "sql"
TOKEN = "token"
SSH = "ssh"
KUBECONFIG = "kubeconfig"
TLS_CLIENT = "tls_client"
JENKINS = "jenkins"

DATABASE = "database"
OTHER = "other"
HOST = "host"
MIDDLEWARE = "middleware"

CUSTOM_SECRET = "secret"
CUSTOM_USER_PASSWORD = "user_password"

_ACCOUNT_TYPES = {
    "mysql": SQL,
    "postgres": SQL,
    "oracle": SQL,
    "mssql": SQL,
    "jenkins": JENKINS,
    "activedirectory": SQL,
    "ssh": SSH,
    "kubernetes": KUBECONFIG,
}

_CUSTOM_ACCOUNT_TYPES = {
    CUSTOM_SECRET: TOKEN,
    CUSTOM_USER_PASSWORD: SQL,
}

_CERTIFICATE_TOOLS = frozenset({"mysql", "redis", "elasticsearch"})

_PICKER_CATEGORIES = {
    SQL: DATABASE,
    TOKEN: OTHER,
    TLS_CLIENT: OTHER,
    SSH: HOST,
    KUBECONFIG: MIDDLEWARE,
    JENKINS: MIDDLEWARE,
}


@dataclass(frozen=True, slots=True)
class _Prefix:
    source: str
    credential_id: str
    name: str
    actor: str


_ACCOUNT = _Prefix(
    source="credential_source",
    credential_id="credential_id",
    name="credential_name",
    actor="credential_actor",
)
_CERTIFICATE = _Prefix(
    source="tls_credential_source",
    credential_id="tls_credential_id",
    name="tls_credential_name",
    actor="tls_credential_actor",
)


def _required_text(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"vault slot requires {label}")


def _positive_team_id(value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("vault slot requires a positive integer team id")


@dataclass(frozen=True, slots=True)
class ManualSlot:
    """手填槽。不保存凭据编号、名称或配置者。"""


@dataclass(frozen=True, slots=True)
class VaultSlot:
    """仓库槽。口令不放在槽里。"""

    credential_id: str
    credential_name: str
    username: str
    domain: str
    team_id: int

    def __post_init__(self) -> None:
        _required_text(self.credential_id, "credential_id")
        if not isinstance(self.credential_name, str):
            raise ValueError("vault slot requires credential_name to be a string")
        _required_text(self.username, "username")
        _required_text(self.domain, "domain")
        _positive_team_id(self.team_id)


Slot = ManualSlot | VaultSlot


def read_slot(config: Mapping[str, Any], *, certificate: bool = False) -> Slot:
    """从配置字典读出一个槽。没有来源，或来源是 manual 时，丢掉凭据编号和配置者。"""
    if not isinstance(config, Mapping):
        raise ValueError("slot config must be a mapping")
    prefix = _prefix(certificate)
    source = config.get(prefix.source)
    if source is None or source == MANUAL:
        return ManualSlot()
    if source != VAULT:
        raise ValueError("credential source must be manual or vault")
    actor = config.get(prefix.actor)
    if not isinstance(actor, Mapping):
        raise ValueError("vault slot requires credential_actor")
    name = config.get(prefix.name, "")
    if name is None:
        name = ""
    return VaultSlot(
        credential_id=config.get(prefix.credential_id),
        credential_name=name,
        username=actor.get("username"),
        domain=actor.get("domain"),
        team_id=actor.get("team_id"),
    )


def write_slot(config: dict[str, Any], slot: Slot, *, certificate: bool = False) -> dict[str, Any]:
    """把槽写回配置，并删掉另一种来源的字段。"""
    _mutable_dict(config)
    _require_slot(slot)
    prefix = _prefix(certificate)
    if isinstance(slot, ManualSlot):
        config[prefix.source] = MANUAL
        config.pop(prefix.credential_id, None)
        config.pop(prefix.name, None)
        config.pop(prefix.actor, None)
        return config
    config[prefix.source] = VAULT
    config[prefix.credential_id] = slot.credential_id
    config[prefix.name] = slot.credential_name
    config[prefix.actor] = {
        "username": slot.username,
        "domain": slot.domain,
        "team_id": slot.team_id,
    }
    return config


def remove_secret_keys(config: dict[str, Any], slot: Slot, secret_keys: Iterable[str]) -> dict[str, Any]:
    """仓库槽删掉调用方点名的口令字段。手填槽保留这些字段。"""
    _mutable_dict(config)
    _require_slot(slot)
    if isinstance(secret_keys, str):
        raise ValueError("secret_keys must be a collection of key names")
    if isinstance(slot, VaultSlot):
        for key in secret_keys:
            config.pop(key, None)
    return config


def account_type(
    tool_name: str | None = None,
    *,
    username: str | None = None,
    api_key_mode: bool = False,
    custom: str | None = None,
) -> str:
    """返回账号槽要使用的凭据类型。

    Redis 在用户名去掉空白后非空时用 sql，否则用 token。
    Elasticsearch 在 api_key_mode 为真时用 token，否则用 sql。
    custom 取 secret 或 user_password，并且不和工具名一起传。
    """
    if custom is not None:
        if tool_name is not None:
            raise ValueError("pass either a tool name or a custom account shape")
        try:
            return _CUSTOM_ACCOUNT_TYPES[custom]
        except KeyError:
            raise ValueError("custom account shape must be secret or user_password") from None
    name = _tool_name(tool_name)
    if name == "redis":
        return SQL if _username_present(username) else TOKEN
    if name == "elasticsearch":
        return TOKEN if api_key_mode else SQL
    try:
        return _ACCOUNT_TYPES[name]
    except KeyError:
        raise ValueError(f"tool has no account slot: {tool_name}") from None


def certificate_type(tool_name: str) -> str | None:
    """MySQL、Redis、Elasticsearch 返回 tls_client。其它工具没有证书槽。"""
    if _tool_name(tool_name) in _CERTIFICATE_TOOLS:
        return TLS_CLIENT
    return None


def picker_category(type_key: str) -> str:
    """返回这个凭据类型在选择器里锁定的分类。"""
    if not isinstance(type_key, str):
        raise ValueError("type key is required")
    try:
        return _PICKER_CATEGORIES[type_key]
    except KeyError:
        raise ValueError(f"no picker category for credential type: {type_key}") from None


def _prefix(certificate: bool) -> _Prefix:
    return _CERTIFICATE if certificate else _ACCOUNT


def _require_slot(slot: Slot) -> None:
    if not isinstance(slot, (ManualSlot, VaultSlot)):
        raise TypeError("slot must be manual or vault")


def _mutable_dict(config: dict[str, Any]) -> None:
    if not isinstance(config, dict):
        raise ValueError("slot config must be a dict")


def _tool_name(tool_name: str | None) -> str:
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ValueError("tool name is required")
    return tool_name.strip().lower()


def _username_present(username: str | None) -> bool:
    if username is None:
        return False
    if not isinstance(username, str):
        raise ValueError("username must be a string")
    return bool(username.strip())
