"""技能工具连接上的凭据槽。

保存时封存仍挂着的仓库槽。测试连接时用点测试的人解析这些槽。
对话执行时用槽上保存的配置者解析，口令只放进这一次调用的副本。
手填沿用工具原来的口令字段。保存和测试解析用调用方传入的人，不用请求体里的配置者。
"""

from __future__ import annotations

import copy
import inspect
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig

from apps.core.utils.team_utils import get_current_team
from apps.opspilot.metis.llm.common.tool_failure import chat_vault_stop_sentence
from apps.opspilot.models import LLMSkill, SkillTools
from apps.opspilot.services.tool_credential_slot import (
    CUSTOM_SECRET,
    CUSTOM_USER_PASSWORD,
    JENKINS,
    KUBECONFIG,
    MANUAL,
    SQL,
    TOKEN,
    VAULT,
    ManualSlot,
    VaultSlot,
    account_type,
    certificate_type,
    read_slot,
    remove_secret_keys,
    write_slot,
)
from apps.system_mgmt.models.user import User as DirectoryUser
from apps.system_mgmt.nats.users import _is_persisted_superuser
from apps.system_mgmt.services.credential_service import CredentialServiceError, resolve_credential

_UNAVAILABLE = "当前凭据不可用，请改为手填或另选一份凭据。"


class VaultSaveRejected(Exception):
    """这次保存仍挂着的仓库凭据，当前编辑者用不了。"""

    def __init__(self) -> None:
        super().__init__(_UNAVAILABLE)


class VaultTestRejected(ValueError):
    """这次测试仍挂着的仓库凭据，点测试的人用不了。"""

    def __init__(self) -> None:
        super().__init__(_UNAVAILABLE)


class ChatVaultFailure(Exception):
    """这次对话解析不了槽上的配置者。调用方只把现有中止文案交给用户。"""

    def __init__(self, locale: str | None = None) -> None:
        super().__init__(chat_vault_stop_sentence(locale))


@dataclass(frozen=True, slots=True)
class VaultActor:
    """当前编辑者。group_list 与 is_superuser 来自请求用户，不是由 team_id 拼出来的。"""

    username: str
    domain: str
    team_id: int
    group_list: Any
    is_superuser: bool

    @staticmethod
    def from_request(request) -> VaultActor:
        user = request.user
        try:
            team_id = int(get_current_team(request))
        except (TypeError, ValueError):
            team_id = 0
        username = getattr(user, "username", "")
        domain = getattr(user, "domain", "")
        group_list = getattr(user, "group_list", None)
        if isinstance(group_list, list):
            group_list = list(group_list)
        return VaultActor(
            username=username if isinstance(username, str) else "",
            domain=domain if isinstance(domain, str) else "",
            team_id=team_id,
            group_list=group_list,
            is_superuser=bool(getattr(user, "is_superuser", False)),
        )


@dataclass(frozen=True, slots=True)
class SshVaultLogin:
    username: str
    password: str
    private_key: str
    passphrase: str


@dataclass(frozen=True, slots=True)
class _Connection:
    name: str
    instance_key: str
    account_secrets: tuple[str, ...]
    certificate_secrets: tuple[str, ...] = ()
    tracks_account_mode: bool = False


_CONNECTIONS = {
    spec.name: spec
    for spec in (
        _Connection("mysql", "mysql_instances", ("user", "password"), ("ssl_ca", "ssl_cert", "ssl_key")),
        _Connection("postgres", "postgres_instances", ("user", "password")),
        _Connection("oracle", "oracle_instances", ("user", "password")),
        _Connection("mssql", "mssql_instances", ("user", "password")),
        _Connection("jenkins", "jenkins_instances", ("jenkins_username", "jenkins_password")),
        _Connection("activedirectory", "ad_instances", ("bind_dn", "bind_password")),
        _Connection(
            "redis",
            "redis_instances",
            ("username", "password"),
            ("ssl_ca_certs", "ssl_certfile", "ssl_keyfile"),
            True,
        ),
        _Connection(
            "elasticsearch",
            "es_instances",
            ("username", "password", "api_key"),
            ("ca_certs", "client_cert", "client_key"),
            True,
        ),
        _Connection("kubernetes", "kubernetes_instances", ("kubeconfig_data",)),
    )
}

_SLOT_KEYS = (
    "credential_source",
    "credential_id",
    "credential_name",
    "credential_actor",
    "tls_credential_source",
    "tls_credential_id",
    "tls_credential_name",
    "tls_credential_actor",
)


def seal_skill_tools(incoming: list, saved: list, editor: VaultActor) -> list:
    """返回要写入的工具列表。不修改 saved。失败时整份列表都不返回。"""
    if not isinstance(editor, VaultActor):
        raise TypeError("editor must be a VaultActor")
    if not isinstance(incoming, list):
        return copy.deepcopy(incoming)
    saved_tools = saved if isinstance(saved, list) else []
    sealed = copy.deepcopy(incoming)
    for tool in sealed:
        if isinstance(tool, dict):
            _seal_tool(tool, _saved_tool(saved_tools, tool), editor)
    return sealed


def seal_tool_params(incoming, editor: VaultActor):
    """封存自定义工具和 MCP 参数上的槽。不修改 incoming。"""
    if not isinstance(editor, VaultActor):
        raise TypeError("editor must be a VaultActor")
    if not isinstance(incoming, dict):
        return copy.deepcopy(incoming)
    sealed = copy.deepcopy(incoming)
    _seal_params_dict(sealed, editor)
    return sealed


def params_claim_vault(params: Mapping) -> bool:
    if not isinstance(params, Mapping):
        return False
    if _mapping_claims_vault(params):
        return True
    kwargs = params.get("kwargs")
    if not isinstance(kwargs, list):
        return False
    return any(isinstance(item, dict) and _mapping_claims_vault(item) for item in kwargs)


def open_mcp_submission(data: Mapping, tester: VaultActor) -> tuple[dict, str | None]:
    """用点测试的人解析提交体里的槽。返回副本，以及根上的仓库 token。

    根上没有仓库槽时，token 为 None，调用方继续用提交的 auth_token。
    """
    if not isinstance(tester, VaultActor):
        raise TypeError("tester must be a VaultActor")
    if not isinstance(data, Mapping):
        raise TypeError("data must be a mapping")
    opened = _open_params_copy(data, tester, rejected=VaultTestRejected)
    if not _root_is_auth_slot(data):
        return opened, None
    token = opened.get("auth_token", "")
    if not isinstance(token, str) or not token.strip():
        raise VaultTestRejected()
    return opened, token


def mcp_authorization(server_name: str, presented: str, locale: str | None = None) -> tuple[str, bool]:
    """按已保存的工具参数解析 MCP token。没有仓库槽时原样返回提交的口令。"""
    shown = presented if isinstance(presented, str) else ""
    row = _skill_tool_by_name(server_name)
    params = row.params if row is not None and isinstance(row.params, dict) else None
    if params is None or not params_claim_vault(params):
        return shown, False
    opened = _open_params_copy(params, None, rejected=ChatVaultFailure, locale=locale)
    if not _root_is_auth_slot(params):
        return shown, False
    token = opened.get("auth_token", "")
    if not isinstance(token, str) or not token.strip():
        raise ChatVaultFailure(locale)
    return token, True


def open_ssh_login(config) -> SshVaultLogin | None:
    """仓库 SSH 用已保存配置者的用户名，加上密码或私钥。手填返回 None。"""
    locale = _locale_from_config(config)
    configurable = config.get("configurable") if isinstance(config, dict) else None
    if not isinstance(configurable, Mapping):
        configurable = {}
    saved = _saved_ssh_flat(configurable.get("skill_id"))
    if saved is not None:
        if _mapping_claims_vault(saved):
            return _ssh_login_from(saved, locale)
        if _mapping_claims_vault(configurable):
            raise ChatVaultFailure(locale)
        return None
    if _mapping_claims_vault(configurable):
        return _ssh_login_from(configurable, locale)
    return None


def caller_stop_sentence(config=None) -> str:
    return chat_vault_stop_sentence(_locale_from_config(config))


def omit_slot_keys(mapping: dict) -> None:
    if isinstance(mapping, dict):
        for key in _SLOT_KEYS:
            mapping.pop(key, None)


def without_slot_keys(mapping: Mapping) -> dict:
    return {key: value for key, value in mapping.items() if key not in _SLOT_KEYS}


def open_for_test(tool_name: str, instance: Mapping, tester: VaultActor) -> dict:
    """用点测试的人解析仍挂着的仓库槽，返回驱动已经接受的新字典。

    不读请求体里的配置者，也不读已保存的技能。手填字段原样留下。
    """
    if not isinstance(tester, VaultActor):
        raise TypeError("tester must be a VaultActor")
    if not isinstance(instance, Mapping):
        raise TypeError("instance must be a mapping")
    spec = _CONNECTIONS.get(_tool_name(tool_name))
    if spec is None:
        raise ValueError("tool has no connection test")
    opened = copy.deepcopy(dict(instance))
    account_id = _remaining_id(opened, certificate=False, rejected=VaultTestRejected)
    account_fields = None
    expected_account = ""
    if account_id:
        if spec.tracks_account_mode:
            expected_account = _submitted_account_mode(spec.name, opened)
        else:
            expected_account = account_type(spec.name)
        account_fields = _resolve_fields(account_id, expected_account, tester)
    cert_fields = None
    expected_cert = certificate_type(spec.name)
    if expected_cert:
        cert_id = _remaining_id(opened, certificate=True, rejected=VaultTestRejected)
        if cert_id:
            cert_fields = _resolve_fields(cert_id, expected_cert, tester)
    if account_fields is not None:
        _project_fields(opened, account_fields, _account_pairs(spec, expected_account))
    if cert_fields is not None:
        _project_fields(opened, cert_fields, _certificate_pairs(spec))
    _strip_slot_keys(opened)
    return opened


def bind_chat_tools(request_tools, skill_id) -> list:
    """仓库槽用已保存的连接。手填实例保留这次提交的口令。不修改已保存的技能。"""
    if not isinstance(request_tools, list):
        return request_tools
    saved_tools = _saved_skill_tools(skill_id)
    bound = copy.deepcopy(request_tools)
    for tool in bound:
        if isinstance(tool, dict):
            _bind_tool(tool, saved_tools)
    return bound


def open_runtime(tool_name: str, config: Mapping) -> dict:
    """返回这一次调用使用的配置副本。仓库口令只写在副本上。"""
    if not isinstance(config, Mapping):
        raise TypeError("config must be a mapping")
    opened = dict(config)
    spec = _CONNECTIONS.get(_tool_name(tool_name))
    if spec is None:
        return opened
    raw = opened.get(spec.instance_key)
    instances = _coerce_instances(raw)
    if not instances:
        return opened
    saved_instances = _saved_connection_instances(opened.get("skill_id"), spec)
    opened_instances = []
    for instance in instances:
        if not isinstance(instance, dict):
            opened_instances.append(instance)
            continue
        saved = _match_saved(saved_instances, instance)
        opened_instances.append(_open_chat_instance(spec, instance, saved))
    if isinstance(raw, str):
        opened[spec.instance_key] = json.dumps(opened_instances, ensure_ascii=False)
    else:
        opened[spec.instance_key] = opened_instances
    return opened


def wrap_vault_tools(tool_name: str, tools: list) -> list:
    """工具执行前把 configurable 换成带口令的副本。解析失败时只返回现有中止文案。"""
    if _CONNECTIONS.get(_tool_name(tool_name)) is None or not isinstance(tools, list):
        return tools
    name = _tool_name(tool_name)
    return [_wrap_tool(name, tool) for tool in tools]


def _wrap_tool(tool_name: str, tool):
    original = getattr(tool, "func", None)
    clone = getattr(tool, "model_copy", None)
    if original is None or clone is None:
        return tool
    accepts_config = "config" in inspect.signature(original).parameters

    def wrapped(*args, config: RunnableConfig = None, **kwargs):
        try:
            opened = _config_with_runtime(tool_name, config)
        except ChatVaultFailure:
            return chat_vault_stop_sentence(_locale_from_config(config))
        if accepts_config:
            return original(*args, config=opened, **kwargs)
        return original(*args, **kwargs)

    wrapped.__annotations__["config"] = RunnableConfig
    return tool.model_copy(update={"func": wrapped})


def _config_with_runtime(tool_name: str, config):
    if not isinstance(config, dict):
        return config
    configurable = config.get("configurable")
    if not isinstance(configurable, Mapping):
        return config
    return {**config, "configurable": open_runtime(tool_name, configurable)}


def _locale_from_config(config) -> str | None:
    if not isinstance(config, dict):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, Mapping):
        return None
    request = configurable.get("graph_request")
    locale = getattr(request, "locale", None) if request is not None else None
    if isinstance(locale, str) and locale.strip():
        return locale
    value = configurable.get("locale")
    if isinstance(value, str) and value.strip():
        return value
    return None


def _saved_skill_tools(skill_id) -> list:
    if isinstance(skill_id, bool) or skill_id in (None, ""):
        return []
    try:
        parsed = int(skill_id)
    except (TypeError, ValueError):
        return []
    skill = LLMSkill.objects.filter(id=parsed).only("tools").first()
    if skill is None or not isinstance(skill.tools, list):
        return []
    return skill.tools


def _saved_connection_instances(skill_id, spec: _Connection) -> list:
    found = []
    for tool in _saved_skill_tools(skill_id):
        if not isinstance(tool, dict):
            continue
        names = {_tool_name(tool.get("name")), _tool_name(tool.get("rawName"))}
        if spec.name not in names:
            continue
        found.extend(_saved_instances(tool, spec.instance_key))
    return found


def _bind_tool(tool: dict, saved_tools: list) -> None:
    saved_tool = _saved_tool(saved_tools, tool)
    if not isinstance(saved_tool, Mapping):
        return
    spec = (
        _CONNECTIONS.get(_tool_name(tool.get("name")))
        or _CONNECTIONS.get(_tool_name(tool.get("rawName")))
        or _CONNECTIONS.get(_tool_name(saved_tool.get("name")))
    )
    if spec is None:
        return
    kwargs = tool.get("kwargs")
    if not isinstance(kwargs, list):
        return
    saved_instances = _saved_instances(saved_tool, spec.instance_key)
    for item in kwargs:
        if isinstance(item, dict) and item.get("key") == spec.instance_key:
            item["value"] = _bind_instances(spec, item.get("value"), saved_instances)


def _bind_instances(spec: _Connection, value: Any, saved_instances: list) -> Any:
    as_text = isinstance(value, str)
    instances = _coerce_instances(value)
    if instances is None:
        return value
    bound = []
    for instance in instances:
        saved = _match_saved(saved_instances, instance)
        if _saved_is_bound(spec, saved):
            bound.append(copy.deepcopy(saved))
        else:
            bound.append(instance)
    if as_text:
        return json.dumps(bound, ensure_ascii=False)
    return bound


def _open_chat_instance(spec: _Connection, submitted: Mapping, saved: Mapping | None) -> dict:
    if _saved_is_bound(spec, saved):
        opened = copy.deepcopy(dict(saved))
        _fill_chat_slots(spec, opened)
    else:
        if _claims_vault(submitted):
            raise ChatVaultFailure()
        opened = copy.deepcopy(dict(submitted))
    _strip_slot_keys(opened)
    return opened


def _fill_chat_slots(spec: _Connection, opened: dict) -> None:
    try:
        account = read_slot(opened)
    except ValueError:
        raise ChatVaultFailure() from None
    if isinstance(account, VaultSlot):
        try:
            expected = _chat_account_type(spec, opened)
            pairs = _account_pairs(spec, expected)
        except (ValueError, VaultTestRejected):
            raise ChatVaultFailure() from None
        _project_fields(opened, _resolve_chat_fields(account, expected), pairs, rejected=ChatVaultFailure)
    certificate = certificate_type(spec.name)
    if not certificate:
        return
    try:
        cert = read_slot(opened, certificate=True)
    except ValueError:
        raise ChatVaultFailure() from None
    if isinstance(cert, VaultSlot):
        try:
            pairs = _certificate_pairs(spec)
        except ValueError:
            raise ChatVaultFailure() from None
        _project_fields(opened, _resolve_chat_fields(cert, certificate), pairs, rejected=ChatVaultFailure)


def _chat_account_type(spec: _Connection, instance: Mapping) -> str:
    if not spec.tracks_account_mode:
        return account_type(spec.name)
    try:
        return _submitted_account_mode(spec.name, instance)
    except ValueError:
        raise ChatVaultFailure() from None


def _resolve_chat_fields(slot: VaultSlot, expected_type: str) -> Mapping:
    actor = _configurer_actor(slot)
    try:
        resolved = resolve_credential(slot.credential_id, actor.team_id, actor)
    except CredentialServiceError:
        raise ChatVaultFailure() from None
    if resolved.get("type") != expected_type:
        raise ChatVaultFailure()
    fields = resolved.get("fields")
    if not isinstance(fields, Mapping):
        raise ChatVaultFailure()
    return fields


def _configurer_actor(slot: VaultSlot) -> VaultActor:
    # 组织名单和超管身份只来自用户表。用 [team_id] 会把已经离开组织的配置者当成仍在组里。
    user = DirectoryUser.objects.filter(username=slot.username, domain=slot.domain).first()
    if user is None:
        raise ChatVaultFailure()
    group_list = user.group_list or ()
    if isinstance(group_list, list):
        group_list = list(group_list)
    return VaultActor(
        username=user.username,
        domain=user.domain,
        team_id=slot.team_id,
        group_list=group_list,
        is_superuser=_is_persisted_superuser(user),
    )


def _saved_is_bound(spec: _Connection, saved: Mapping | None) -> bool:
    if not isinstance(saved, Mapping):
        return False
    try:
        if isinstance(read_slot(saved), VaultSlot):
            return True
    except ValueError:
        return True
    if not certificate_type(spec.name):
        return False
    try:
        return isinstance(read_slot(saved, certificate=True), VaultSlot)
    except ValueError:
        return True


def _claims_vault(instance: Mapping) -> bool:
    for key in ("credential_source", "tls_credential_source"):
        source = instance.get(key)
        if source not in (None, "", MANUAL):
            return True
    return False


def _resolve_fields(credential_id: str, expected_type: str, tester: VaultActor) -> Mapping:
    try:
        resolved = resolve_credential(credential_id, tester.team_id, tester)
    except CredentialServiceError:
        raise VaultTestRejected() from None
    if resolved.get("type") != expected_type:
        raise VaultTestRejected()
    fields = resolved.get("fields")
    if not isinstance(fields, Mapping):
        raise VaultTestRejected()
    return fields


def _account_pairs(spec: _Connection, expected_type: str) -> tuple[tuple[str, str], ...]:
    # token 只有一段密文，写到账号口令的最后一项。Redis 是 password，Elasticsearch 是 api_key。
    # sql 的 username、password 写到前两项。kubeconfig 写到唯一一项。
    if expected_type in (SQL, JENKINS):
        sources = ("username", "password")
        targets = spec.account_secrets[: len(sources)]
    elif expected_type == TOKEN:
        sources = ("token",)
        targets = spec.account_secrets[-1:]
    elif expected_type == KUBECONFIG:
        sources = ("kubeconfig",)
        targets = spec.account_secrets[:1]
    else:
        raise VaultTestRejected()
    if len(targets) != len(sources):
        raise ValueError("account projection does not match this tool")
    return tuple(zip(sources, targets))


def _certificate_pairs(spec: _Connection) -> tuple[tuple[str, str], ...]:
    sources = ("ca", "cert", "key")
    if len(spec.certificate_secrets) != len(sources):
        raise ValueError("certificate projection does not match this tool")
    return tuple(zip(sources, spec.certificate_secrets))


def _project_fields(
    opened: dict,
    fields: Mapping,
    pairs: tuple[tuple[str, str], ...],
    *,
    rejected: type[Exception] = VaultTestRejected,
) -> None:
    for source, target in pairs:
        value = fields.get(source, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise rejected()
        opened[target] = value


def _strip_slot_keys(opened: dict) -> None:
    for key in _SLOT_KEYS:
        opened.pop(key, None)


def _seal_tool(tool: dict, saved_tool: Mapping | None, editor: VaultActor) -> None:
    if _tool_name(tool.get("name")) == "ssh" or _tool_name(tool.get("rawName")) == "ssh":
        _seal_ssh_tool(tool, editor)
        return
    spec = _CONNECTIONS.get(_tool_name(tool.get("name")))
    if spec is None:
        return
    kwargs = tool.get("kwargs")
    if not isinstance(kwargs, list):
        return
    saved_instances = _saved_instances(saved_tool, spec.instance_key)
    for item in kwargs:
        if not isinstance(item, dict) or item.get("key") != spec.instance_key:
            continue
        item["value"] = _seal_value(spec, item.get("value"), saved_instances, editor)


def _seal_value(spec: _Connection, value: Any, saved_instances: list, editor: VaultActor) -> Any:
    as_text = isinstance(value, str)
    instances = _coerce_instances(value)
    if instances is None:
        return value
    sealed = [_seal_instance(spec, instance, _match_saved(saved_instances, instance), editor) for instance in instances]
    if as_text:
        return json.dumps(sealed, ensure_ascii=False)
    return sealed


def _seal_instance(spec: _Connection, instance: Any, saved: Mapping | None, editor: VaultActor) -> Any:
    if not isinstance(instance, dict):
        return instance
    expected_account = _prepare_account(spec, instance, saved)
    account_id = _remaining_id(instance, certificate=False)
    certificate = certificate_type(spec.name)
    cert_id = _remaining_id(instance, certificate=True) if certificate else ""
    account_name = _resolved_name(account_id, expected_account, editor) if account_id else ""
    cert_name = _resolved_name(cert_id, certificate, editor) if cert_id else ""
    _store_slot(instance, account_id, account_name, editor, spec.account_secrets, certificate=False)
    if certificate:
        _store_slot(instance, cert_id, cert_name, editor, spec.certificate_secrets, certificate=True)
    return instance


def _prepare_account(spec: _Connection, instance: dict, saved: Mapping | None) -> str:
    if not spec.tracks_account_mode:
        return account_type(spec.name)
    mode = _submitted_account_mode(spec.name, instance)
    saved_mode = saved.get("account_mode") if isinstance(saved, Mapping) else None
    submitted_id = _text_id(instance.get("credential_id"))
    if saved_mode in (SQL, TOKEN) and mode != saved_mode and submitted_id == _saved_account_id(saved):
        instance["credential_source"] = MANUAL
    instance["account_mode"] = mode
    return mode


def _submitted_account_mode(tool_name: str, instance: Mapping) -> str:
    if tool_name == "redis":
        if "username" in instance:
            username = instance.get("username")
            if username is not None and not isinstance(username, str):
                raise ValueError("username must be a string")
            return account_type(tool_name, username=username)
        return _persisted_account_mode(instance, account_type(tool_name, username=None))
    if "api_key_mode" in instance:
        return account_type(tool_name, api_key_mode=_api_key_mode(instance.get("api_key_mode")))
    return _persisted_account_mode(instance, account_type(tool_name, api_key_mode=False))


def _persisted_account_mode(instance: Mapping, default: str) -> str:
    mode = instance.get("account_mode")
    if mode in (SQL, TOKEN):
        return mode
    return default


def _api_key_mode(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _remaining_id(
    instance: Mapping,
    *,
    certificate: bool,
    rejected: type[Exception] = VaultSaveRejected,
) -> str:
    source_key = "tls_credential_source" if certificate else "credential_source"
    id_key = "tls_credential_id" if certificate else "credential_id"
    source = instance.get(source_key)
    if source in (None, MANUAL):
        return ""
    if source != VAULT:
        raise rejected()
    credential_id = _text_id(instance.get(id_key))
    if not credential_id:
        raise rejected()
    return credential_id


def _resolved_name(credential_id: str, expected_type: str, editor: VaultActor) -> str:
    try:
        resolved = resolve_credential(credential_id, editor.team_id, editor)
    except CredentialServiceError:
        raise VaultSaveRejected() from None
    if resolved.get("type") != expected_type:
        raise VaultSaveRejected()
    name = resolved.get("name")
    if not isinstance(name, str):
        raise VaultSaveRejected()
    return name


def _store_slot(
    instance: dict,
    credential_id: str,
    credential_name: str,
    editor: VaultActor,
    secret_keys: tuple[str, ...],
    *,
    certificate: bool,
) -> None:
    if credential_id:
        slot = VaultSlot(
            credential_id=credential_id,
            credential_name=credential_name,
            username=editor.username,
            domain=editor.domain,
            team_id=editor.team_id,
        )
    else:
        slot = ManualSlot()
    write_slot(instance, slot, certificate=certificate)
    remove_secret_keys(instance, slot, secret_keys)


def _saved_account_id(saved: Mapping | None) -> str:
    if not isinstance(saved, Mapping):
        return ""
    try:
        slot = read_slot(saved)
    except ValueError:
        return ""
    if isinstance(slot, VaultSlot):
        return _text_id(slot.credential_id)
    return ""


def _saved_tool(saved_tools: list, tool: Mapping) -> Mapping | None:
    tool_id = tool.get("id")
    if tool_id is not None:
        for saved in saved_tools:
            if isinstance(saved, dict) and saved.get("id") == tool_id:
                return saved
        return None
    name = tool.get("name")
    if not isinstance(name, str):
        return None
    for saved in saved_tools:
        if isinstance(saved, dict) and saved.get("name") == name:
            return saved
    return None


def _saved_instances(saved_tool: Mapping | None, instance_key: str) -> list:
    if not isinstance(saved_tool, Mapping):
        return []
    kwargs = saved_tool.get("kwargs")
    if not isinstance(kwargs, list):
        return []
    for item in kwargs:
        if isinstance(item, dict) and item.get("key") == instance_key:
            return _coerce_instances(item.get("value")) or []
    return []


def _match_saved(saved_instances: list, instance: Any) -> Mapping | None:
    if not isinstance(instance, dict):
        return None
    ident = instance.get("id")
    if ident in (None, ""):
        return None
    for saved in saved_instances:
        if isinstance(saved, dict) and saved.get("id") == ident:
            return saved
    return None


def _coerce_instances(value: Any) -> list | None:
    if isinstance(value, list):
        return value
    if not isinstance(value, str):
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list):
        return parsed
    return None


def _tool_name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _text_id(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()


_ACCOUNT_FIELDS = ("credential_source", "credential_id", "credential_name", "credential_actor")
_SSH_SECRET_KEYS = ("password", "private_key")


def _mapping_claims_vault(mapping: Mapping | None) -> bool:
    return isinstance(mapping, Mapping) and _claims_vault(mapping)


def _present(value: Any) -> bool:
    return value not in (None, "")


def _kwarg_key(item: Mapping) -> str:
    key = item.get("key")
    if not isinstance(key, str):
        return ""
    return key.strip().lower()


def _should_seal_item(item: Mapping) -> bool:
    if _present(item.get("credential_source")):
        return True
    return _present(item.get("value"))


def _username_password(kwargs: list) -> tuple[dict | None, dict | None]:
    username = None
    password = None
    for item in kwargs:
        if not isinstance(item, dict):
            continue
        key = _kwarg_key(item)
        if key == "username" and username is None:
            username = item
        elif key == "password" and password is None:
            password = item
    return username, password


def _copy_account_fields(dest: dict, src: Mapping) -> None:
    if _present(dest.get("credential_source")) or not _present(src.get("credential_source")):
        return
    for key in _ACCOUNT_FIELDS:
        if key in src:
            dest[key] = copy.deepcopy(src[key])


def _drop_account_fields(item: dict) -> None:
    for key in _ACCOUNT_FIELDS:
        item.pop(key, None)


def _raise_rejected(rejected: type[Exception], locale: str | None) -> None:
    if rejected is ChatVaultFailure:
        raise ChatVaultFailure(locale)
    raise rejected()


def _seal_bound_slot(target: dict, expected: str, secret_keys: tuple[str, ...], editor: VaultActor) -> None:
    credential_id = _remaining_id(target, certificate=False)
    name = _resolved_name(credential_id, expected, editor) if credential_id else ""
    _store_slot(target, credential_id, name, editor, secret_keys, certificate=False)


def _seal_params_dict(params: dict, editor: VaultActor) -> None:
    kwargs = params.get("kwargs")
    items = kwargs if isinstance(kwargs, list) else []
    username, password = _username_password(items)
    if username is not None and password is not None and _present(params.get("credential_source")) and "auth_token" not in params:
        _copy_account_fields(password, params)
        _drop_account_fields(params)
    if _present(params.get("credential_source")) or _present(params.get("auth_token")):
        _seal_bound_slot(params, account_type(custom=CUSTOM_SECRET), ("auth_token",), editor)
    if isinstance(kwargs, list):
        _seal_kwargs_slots(kwargs, editor)


def _seal_kwargs_slots(kwargs: list, editor: VaultActor) -> None:
    username, password = _username_password(kwargs)
    paired = set()
    if username is not None and password is not None and (_should_seal_item(username) or _should_seal_item(password)):
        _copy_account_fields(password, username)
        _seal_bound_slot(password, account_type(custom=CUSTOM_USER_PASSWORD), ("value",), editor)
        _drop_account_fields(username)
        try:
            vault = isinstance(read_slot(password), VaultSlot)
        except ValueError:
            raise VaultSaveRejected() from None
        if vault:
            username.pop("value", None)
        paired.add(id(password))
    for item in kwargs:
        if not isinstance(item, dict) or id(item) in paired or not _should_seal_item(item):
            continue
        if item.get("type") == "password" or _present(item.get("credential_source")):
            _seal_bound_slot(item, account_type(custom=CUSTOM_SECRET), ("value",), editor)


def _root_is_auth_slot(params: Mapping) -> bool:
    if not _mapping_claims_vault(params):
        return False
    if "auth_token" in params:
        return True
    kwargs = params.get("kwargs")
    username, password = _username_password(kwargs if isinstance(kwargs, list) else [])
    return username is None or password is None


def _open_params_copy(params: Mapping, actor: VaultActor | None, *, rejected: type[Exception], locale: str | None = None) -> dict:
    opened = copy.deepcopy(dict(params))
    _fill_params(opened, actor, rejected=rejected, locale=locale)
    omit_slot_keys(opened)
    kwargs = opened.get("kwargs")
    if isinstance(kwargs, list):
        for item in kwargs:
            if isinstance(item, dict):
                omit_slot_keys(item)
    return opened


def _fill_params(opened: dict, actor: VaultActor | None, *, rejected: type[Exception], locale: str | None) -> None:
    kwargs = opened.get("kwargs")
    items = kwargs if isinstance(kwargs, list) else []
    username, password = _username_password(items)
    root_used_for_pair = False
    holder = None
    if username is not None and password is not None:
        if _mapping_claims_vault(password):
            holder = password
        elif _mapping_claims_vault(username):
            holder = username
        elif _mapping_claims_vault(opened) and "auth_token" not in opened:
            holder = opened
            root_used_for_pair = True
        if holder is not None:
            _fill_user_password(username, password, holder, actor, rejected, locale)
    if _mapping_claims_vault(opened) and not root_used_for_pair:
        _fill_account(opened, account_type(custom=CUSTOM_SECRET), (("token", "auth_token"),), actor, rejected, locale)
    skip = {id(username), id(password)} if holder is not None else set()
    for item in items:
        if not isinstance(item, dict) or id(item) in skip or not _mapping_claims_vault(item):
            continue
        _fill_account(item, account_type(custom=CUSTOM_SECRET), (("token", "value"),), actor, rejected, locale)


def _fill_user_password(username: dict, password: dict, holder: Mapping, actor, rejected, locale) -> None:
    temp = {key: copy.deepcopy(holder[key]) for key in _ACCOUNT_FIELDS if key in holder}
    _fill_account(
        temp,
        account_type(custom=CUSTOM_USER_PASSWORD),
        (("username", "username"), ("password", "password")),
        actor,
        rejected,
        locale,
    )
    if "username" in temp:
        username["value"] = temp["username"]
    if "password" in temp:
        password["value"] = temp["password"]


def _fill_account(target: dict, expected: str, pairs, actor: VaultActor | None, rejected: type[Exception], locale: str | None) -> None:
    try:
        slot = read_slot(target)
    except ValueError:
        _raise_rejected(rejected, locale)
    if not isinstance(slot, VaultSlot):
        return
    if actor is None:
        try:
            fields = _resolve_chat_fields(slot, expected)
        except ChatVaultFailure:
            raise ChatVaultFailure(locale) from None
    else:
        fields = _resolve_fields(slot.credential_id, expected, actor)
    try:
        _project_fields(target, fields, pairs, rejected=rejected)
    except ChatVaultFailure:
        raise ChatVaultFailure(locale) from None


def _skill_tool_by_name(name: str):
    if not isinstance(name, str) or not name.strip():
        return None
    try:
        return SkillTools.objects.filter(name=name).only("params").first()
    except RuntimeError as exc:
        # 不打开数据库的单元测试仍按请求里的口令组 MCP 头。
        if "Database access not allowed" in str(exc):
            return None
        raise


def _ssh_flat(tool: Mapping) -> dict:
    flat: dict = {}
    for key in _ACCOUNT_FIELDS:
        if key in tool:
            flat[key] = copy.deepcopy(tool[key])
    kwargs = tool.get("kwargs")
    if not isinstance(kwargs, list):
        return flat
    for item in kwargs:
        if not isinstance(item, dict):
            continue
        key = item.get("key")
        if isinstance(key, str) and key:
            flat[key] = copy.deepcopy(item.get("value"))
        if _present(item.get("credential_source")):
            for slot_key in _ACCOUNT_FIELDS:
                if slot_key in item:
                    flat[slot_key] = copy.deepcopy(item[slot_key])
    return flat


def _write_ssh_flat(tool: dict, flat: dict) -> None:
    for key in _ACCOUNT_FIELDS:
        if key in flat:
            tool[key] = flat[key]
        else:
            tool.pop(key, None)
    kwargs = tool.get("kwargs")
    rebuilt = []
    if isinstance(kwargs, list):
        for item in kwargs:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"]:
                rebuilt.append(item)
                continue
            key = item["key"]
            if key in _ACCOUNT_FIELDS or key not in flat:
                continue
            updated = {name: value for name, value in item.items() if name not in _ACCOUNT_FIELDS}
            updated["value"] = flat[key]
            rebuilt.append(updated)
    tool["kwargs"] = rebuilt


def _seal_ssh_tool(tool: dict, editor: VaultActor) -> None:
    flat = _ssh_flat(tool)
    if not _present(flat.get("credential_source")) and "password" not in flat and "private_key" not in flat:
        return
    _seal_bound_slot(flat, account_type("ssh"), _SSH_SECRET_KEYS, editor)
    _write_ssh_flat(tool, flat)


def _saved_ssh_flat(skill_id) -> dict | None:
    for tool in _saved_skill_tools(skill_id):
        if not isinstance(tool, dict):
            continue
        names = {_tool_name(tool.get("name")), _tool_name(tool.get("rawName"))}
        if "ssh" not in names:
            continue
        return _ssh_flat(tool)
    return None


def _field_text(fields: Mapping, key: str, locale: str | None) -> str:
    value = fields.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ChatVaultFailure(locale)
    return value


def _ssh_login_from(source: Mapping, locale: str | None) -> SshVaultLogin:
    try:
        slot = read_slot(source)
    except ValueError:
        raise ChatVaultFailure(locale) from None
    if not isinstance(slot, VaultSlot):
        raise ChatVaultFailure(locale)
    try:
        fields = _resolve_chat_fields(slot, account_type("ssh"))
    except ChatVaultFailure:
        raise ChatVaultFailure(locale) from None
    username = _field_text(fields, "username", locale)
    password = _field_text(fields, "password", locale)
    private_key = _field_text(fields, "private_key", locale)
    passphrase = _field_text(fields, "passphrase", locale)
    if not username.strip() or (not password.strip() and not private_key.strip()):
        raise ChatVaultFailure(locale)
    return SshVaultLogin(username=username, password=password, private_key=private_key, passphrase=passphrase)
