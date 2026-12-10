"""技能保存封存工具凭据槽。走 LLMViewSet 的真实创建和更新。"""

import copy
import json
from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.opspilot.models import LLMSkill
from apps.opspilot.viewsets.llm_view import LLMViewSet
from apps.system_mgmt.models import CredentialType, Group
from apps.system_mgmt.services.credential_service import create_credential, seed_builtin_types

pytestmark = pytest.mark.django_db

REJECTED = "当前凭据不可用，请改为手填或另选一份凭据。"
VIEW = "apps.opspilot.viewsets.llm_view"


def _body(response):
    if hasattr(response, "data"):
        return response.data
    return json.loads(response.content.decode("utf-8"))


def _group(name):
    return Group.objects.create(name=name, parent_id=0, is_delete=False)


def _user(group, *, username, domain, superuser=True, groups=None):
    user = User.objects.create_user(
        username=username,
        password="x",
        domain=domain,
        locale="en",
        group_list=groups if groups is not None else [{"id": group.id, "name": group.name}],
    )
    user.is_superuser = superuser
    if not superuser:
        user.roles = ["opspilot--module_admin"]
    user.save()
    if not superuser:
        user.permission = {"opspilot": {"skill_setting-Edit"}}
    return user


def _seeder(group):
    return SimpleNamespace(
        username="seeder",
        domain="domain.com",
        current_team=group.id,
        group_list=[{"id": group.id, "name": group.name}],
        is_superuser=True,
    )


def _types():
    seed_builtin_types()
    CredentialType.objects.update_or_create(
        key="tls_client",
        defaults={
            "name": "客户端证书",
            "is_builtin": False,
            "categories": ["other"],
            "fields": [
                {"id": "ca", "name": "CA", "kind": "secret", "required": False},
                {"id": "cert", "name": "证书", "kind": "secret", "required": False},
                {"id": "key", "name": "私钥", "kind": "secret", "required": False},
            ],
        },
    )


def _credential(group, *, type_key, name, fields):
    return create_credential(
        {"name": name, "type": type_key, "group_id": group.id, "fields": fields},
        _seeder(group),
    )


def _sql_credential(group, name):
    return _credential(
        group,
        type_key="sql",
        name=name,
        fields={"username": "vault-user", "password": "VAULT-SECRET-9f3a"},
    )


def _tools(name, key, instance, tool_id=8):
    return [{"id": tool_id, "name": name, "kwargs": [{"key": key, "value": [instance]}]}]


def _put(skill, data, user, team_id):
    factory = APIRequestFactory()
    request = factory.put("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return LLMViewSet.as_view({"put": "update"})(request, pk=skill.id)


def _post(data, user, team_id):
    factory = APIRequestFactory()
    request = factory.post("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return LLMViewSet.as_view({"post": "create"})(request)


def _instance(skill, key):
    skill.refresh_from_db()
    for tool in skill.tools:
        for item in tool.get("kwargs") or []:
            if item.get("key") == key:
                return item["value"][0]
    raise AssertionError(key)


def _editor(user, group):
    return {"username": user.username, "domain": user.domain, "team_id": group.id}


def _payload(skill, user, **extra):
    data = {"name": skill.name, "team": list(skill.team)}
    data.update(extra)
    return data


def test_update_vault_mysql_stores_resolve_name_and_editor_without_password(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-mysql-home")
    user = _user(group, username="mysql-editor", domain="editors.example")
    credential = _sql_credential(group, "库内 MySQL")
    skill = LLMSkill.objects.create(
        name="mysql-skill",
        team=[group.id],
        tools=_tools(
            "mysql",
            "mysql_instances",
            {"id": "db-1", "host": "db-old.internal", "user": "old-user", "password": "OLD-PASSWORD"},
        ),
    )
    incoming = {
        "id": "db-1",
        "host": "db-new.internal",
        "port": 3306,
        "database": "app",
        "user": "db-user",
        "password": "SEAL-PASSWORD-9f3a",
        "ssl_ca": "MANUAL-CA",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
    }

    response = _put(skill, _payload(skill, user, tools=_tools("mysql", "mysql_instances", incoming)), user, group.id)

    assert _body(response)["result"] is True
    stored = _instance(skill, "mysql_instances")
    assert stored["host"] == "db-new.internal"
    assert stored["credential_source"] == "vault"
    assert stored["credential_id"] == credential.credential_id
    assert stored["credential_name"] == "库内 MySQL"
    assert stored["credential_actor"] == _editor(user, group)
    assert stored["ssl_ca"] == "MANUAL-CA"
    assert stored["tls_credential_source"] == "manual"
    assert "user" not in stored
    assert "password" not in stored
    assert "credential_name" in stored and stored["credential_name"] != "CLIENT-CRED-NAME"
    rendered = json.dumps(skill.tools, ensure_ascii=False)
    assert "SEAL-PASSWORD-9f3a" not in rendered
    assert "VAULT-SECRET-9f3a" not in rendered
    assert "forged-editor" not in rendered


def test_update_manual_mysql_drops_credential_reference_and_keeps_password(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("seal-manual-home")
    user = _user(group, username="manual-editor", domain="editors.example")
    skill = LLMSkill.objects.create(name="manual-skill", team=[group.id], tools=[])
    incoming = {
        "id": "db-1",
        "host": "db.internal",
        "user": "kept-user",
        "password": "kept-secret",
        "ssl_ca": "kept-ca",
        "credential_source": "manual",
        "credential_id": "crd-drop-me",
        "credential_name": "drop-name",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": group.id},
        "tls_credential_source": "manual",
        "tls_credential_id": "tls-drop",
        "tls_credential_name": "tls-name",
        "tls_credential_actor": {"username": "forged-tls", "domain": "forged.example", "team_id": group.id},
    }

    response = _put(skill, _payload(skill, user, tools=_tools("mysql", "mysql_instances", incoming)), user, group.id)

    assert _body(response)["result"] is True
    stored = _instance(skill, "mysql_instances")
    assert stored["password"] == "kept-secret"
    assert stored["user"] == "kept-user"
    assert stored["ssl_ca"] == "kept-ca"
    assert stored["credential_source"] == "manual"
    assert stored["tls_credential_source"] == "manual"
    assert "credential_id" not in stored
    assert "credential_name" not in stored
    assert "credential_actor" not in stored
    assert "tls_credential_id" not in stored
    assert "tls_credential_name" not in stored
    assert "tls_credential_actor" not in stored


def test_update_rejects_when_editor_cannot_resolve_bound_credential(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    home = _group("seal-deny-home")
    other = _group("seal-deny-other")
    editor = _user(
        home,
        username="outsider-editor",
        domain="out.example",
        superuser=False,
        groups=[{"id": other.id, "name": other.name}],
    )
    credential = _sql_credential(home, "别人的库")
    saved_instance = {
        "id": "db-1",
        "host": "db-old.internal",
        "database": "app",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "库内 MySQL",
        "credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": home.id},
        "tls_credential_source": "manual",
    }
    skill = LLMSkill.objects.create(
        name="bound-skill",
        team=[home.id],
        tools=_tools("mysql", "mysql_instances", saved_instance),
    )
    original = copy.deepcopy(skill.tools)
    incoming = {
        **saved_instance,
        "host": "10.9.9.9",
        "password": "SEAL-PASSWORD-9f3a",
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": {"username": "outsider-editor", "domain": "out.example", "team_id": home.id},
    }

    response = _put(
        skill,
        {"name": "should-not-rename", "team": [home.id], "tools": _tools("mysql", "mysql_instances", incoming)},
        editor,
        home.id,
    )

    body = _body(response)
    assert body["result"] is False
    assert body["message"] == REJECTED
    rendered = json.dumps(body, ensure_ascii=False)
    assert credential.credential_id not in rendered
    assert "SEAL-PASSWORD-9f3a" not in rendered
    assert "outsider-editor" not in rendered
    assert "keeper-configurer" not in rendered
    skill.refresh_from_db()
    assert skill.name == "bound-skill"
    assert skill.tools == original


def test_update_without_tools_keeps_binding_and_configurer(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-prompt-home")
    editor = _user(group, username="prompt-editor", domain="editors.example")
    credential = _sql_credential(group, "库内 MySQL")
    tools = _tools(
        "mysql",
        "mysql_instances",
        {
            "id": "db-1",
            "host": "db.internal",
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "库内 MySQL",
            "credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": group.id},
        },
    )
    skill = LLMSkill.objects.create(name="prompt-skill", team=[group.id], skill_prompt="旧提示", tools=tools)

    response = _put(skill, {"name": "renamed", "team": [group.id], "skill_prompt": "新提示"}, editor, group.id)

    assert _body(response)["result"] is True
    skill.refresh_from_db()
    assert skill.name == "renamed"
    assert skill.skill_prompt == "新提示"
    assert skill.tools == tools
    assert skill.tools[0]["kwargs"][0]["value"][0]["credential_actor"]["username"] == "keeper-configurer"


def test_update_redis_mode_switch_same_credential_drops_account_and_keeps_tls(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-redis-home")
    user = _user(group, username="redis-editor", domain="editors.example")
    account = _sql_credential(group, "Redis 账号")
    tls = _credential(group, type_key="tls_client", name="Redis 证书", fields={"ca": "pem-ca"})
    skill = LLMSkill.objects.create(name="redis-skill", team=[group.id], tools=[])
    first = {
        "id": "r1",
        "url": "redis://old",
        "username": "alice",
        "password": "SEAL-PASSWORD-9f3a",
        "ssl_ca_certs": "INLINE-CA",
        "ssl_certfile": "INLINE-CERT",
        "ssl_keyfile": "INLINE-KEY",
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_name": "CLIENT-SQL-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
        "tls_credential_source": "vault",
        "tls_credential_id": tls.credential_id,
        "tls_credential_name": "CLIENT-TLS-NAME",
        "tls_credential_actor": {"username": "forged-tls", "domain": "forged.example", "team_id": 999},
    }

    assert _body(_put(skill, _payload(skill, user, tools=_tools("redis", "redis_instances", first)), user, group.id))["result"] is True
    stored = _instance(skill, "redis_instances")
    assert stored["account_mode"] == "sql"
    assert stored["credential_id"] == account.credential_id
    assert stored["credential_name"] == "Redis 账号"
    assert stored["tls_credential_id"] == tls.credential_id
    assert "username" not in stored
    assert "password" not in stored
    assert "ssl_ca_certs" not in stored

    switched = {
        "id": "r1",
        "url": "redis://new",
        "username": "",
        "password": "kept-after-manual",
        "ssl_ca_certs": "INLINE-CA",
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_name": "CLIENT-SQL-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
        "tls_credential_source": "vault",
        "tls_credential_id": tls.credential_id,
        "tls_credential_name": "CLIENT-TLS-NAME",
        "tls_credential_actor": {"username": "forged-tls", "domain": "forged.example", "team_id": 999},
    }
    assert _body(_put(skill, _payload(skill, user, tools=_tools("redis", "redis_instances", switched)), user, group.id))["result"] is True
    stored = _instance(skill, "redis_instances")
    assert stored["account_mode"] == "token"
    assert stored["url"] == "redis://new"
    assert stored["credential_source"] == "manual"
    assert stored["password"] == "kept-after-manual"
    assert "credential_id" not in stored
    assert "credential_actor" not in stored
    assert stored["tls_credential_source"] == "vault"
    assert stored["tls_credential_id"] == tls.credential_id
    assert stored["tls_credential_name"] == "Redis 证书"
    assert stored["tls_credential_actor"] == _editor(user, group)
    assert "ssl_ca_certs" not in stored
    assert account.credential_id not in json.dumps(stored["tls_credential_actor"])


def test_update_redis_mode_switch_new_credential_keeps_account(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-redis-switch-home")
    user = _user(group, username="redis-switch-editor", domain="editors.example")
    previous = _sql_credential(group, "旧 Redis 账号")
    chosen = _credential(group, type_key="token", name="新 Redis 令牌", fields={"token": "VAULT-TOKEN-9f3a"})
    tls = _credential(group, type_key="tls_client", name="Redis 证书", fields={"ca": "pem-ca"})
    saved = {
        "id": "r1",
        "url": "redis://old",
        "account_mode": "sql",
        "credential_source": "vault",
        "credential_id": previous.credential_id,
        "credential_name": "旧 Redis 账号",
        "credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": group.id},
        "tls_credential_source": "vault",
        "tls_credential_id": tls.credential_id,
        "tls_credential_name": "Redis 证书",
        "tls_credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": group.id},
    }
    skill = LLMSkill.objects.create(name="redis-switch", team=[group.id], tools=_tools("redis", "redis_instances", saved))
    incoming = {
        "id": "r1",
        "url": "redis://new",
        "username": "",
        "account_mode": "sql",
        "credential_source": "vault",
        "credential_id": chosen.credential_id,
        "credential_name": "CLIENT-TOKEN-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
        "tls_credential_source": "vault",
        "tls_credential_id": tls.credential_id,
        "tls_credential_name": "CLIENT-TLS-NAME",
        "tls_credential_actor": {"username": "forged-tls", "domain": "forged.example", "team_id": 999},
    }

    assert _body(_put(skill, _payload(skill, user, tools=_tools("redis", "redis_instances", incoming)), user, group.id))["result"] is True
    stored = _instance(skill, "redis_instances")
    assert stored["account_mode"] == "token"
    assert stored["url"] == "redis://new"
    assert stored["credential_source"] == "vault"
    assert stored["credential_id"] == chosen.credential_id
    assert stored["credential_name"] == "新 Redis 令牌"
    assert stored["credential_actor"] == _editor(user, group)
    assert stored["tls_credential_id"] == tls.credential_id
    assert "username" not in stored
    assert "VAULT-TOKEN-9f3a" not in json.dumps(skill.tools, ensure_ascii=False)


def test_update_redis_vault_without_username_keeps_sql_binding(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-redis-keep-home")
    user = _user(group, username="redis-keep-editor", domain="editors.example")
    account = _sql_credential(group, "Redis 账号")
    saved = {
        "id": "r1",
        "url": "redis://old",
        "account_mode": "sql",
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_name": "Redis 账号",
        "credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": group.id},
        "tls_credential_source": "manual",
    }
    skill = LLMSkill.objects.create(name="redis-keep", team=[group.id], tools=_tools("redis", "redis_instances", saved))
    incoming = {
        "id": "r1",
        "url": "redis://kept",
        "account_mode": "sql",
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_name": "CLIENT-SQL-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
    }

    assert _body(_put(skill, _payload(skill, user, tools=_tools("redis", "redis_instances", incoming)), user, group.id))["result"] is True
    stored = _instance(skill, "redis_instances")
    assert stored["account_mode"] == "sql"
    assert stored["url"] == "redis://kept"
    assert stored["credential_id"] == account.credential_id
    assert stored["credential_name"] == "Redis 账号"
    assert stored["credential_actor"] == _editor(user, group)
    assert "username" not in stored


def test_update_rejects_vault_source_without_credential_id(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("seal-blank-home")
    user = _user(group, username="blank-editor", domain="editors.example")
    saved = {"id": "db-1", "host": "db-old.internal", "password": "kept-secret", "credential_source": "manual"}
    skill = LLMSkill.objects.create(name="blank-skill", team=[group.id], tools=_tools("mysql", "mysql_instances", saved))
    original = copy.deepcopy(skill.tools)
    incoming = {**saved, "host": "db-new.internal", "credential_source": "vault", "credential_id": "   "}

    response = _put(skill, _payload(skill, user, tools=_tools("mysql", "mysql_instances", incoming)), user, group.id)

    assert _body(response)["message"] == REJECTED
    skill.refresh_from_db()
    assert skill.tools == original


def test_update_rejects_when_certificate_slot_cannot_resolve(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-cert-home")
    user = _user(group, username="cert-editor", domain="editors.example")
    account = _sql_credential(group, "库内 MySQL")
    saved = {
        "id": "db-1",
        "host": "db-old.internal",
        "credential_source": "vault",
        "credential_id": account.credential_id,
        "credential_name": "库内 MySQL",
        "credential_actor": {"username": "keeper-configurer", "domain": "kept.example", "team_id": group.id},
        "tls_credential_source": "manual",
    }
    skill = LLMSkill.objects.create(name="cert-skill", team=[group.id], tools=_tools("mysql", "mysql_instances", saved))
    original = copy.deepcopy(skill.tools)
    incoming = {
        **saved,
        "host": "db-new.internal",
        "tls_credential_source": "vault",
        "tls_credential_id": "tls-missing-9f3a",
        "tls_credential_name": "CLIENT-TLS-NAME",
    }

    response = _put(skill, _payload(skill, user, tools=_tools("mysql", "mysql_instances", incoming)), user, group.id)

    body = _body(response)
    assert body["result"] is False
    assert body["message"] == REJECTED
    assert "tls-missing-9f3a" not in json.dumps(body, ensure_ascii=False)
    skill.refresh_from_db()
    assert skill.tools == original


def test_create_vault_mysql_stores_reference_without_password(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    _types()
    group = _group("seal-create-home")
    user = _user(group, username="create-editor", domain="editors.example")
    credential = _sql_credential(group, "库内 MySQL")
    incoming = {
        "id": "db-1",
        "host": "db.internal",
        "user": "db-user",
        "password": "SEAL-PASSWORD-9f3a",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "CLIENT-CRED-NAME",
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": 999},
    }

    response = _post(
        {
            "name": "created-skill",
            "team": [group.id],
            "tools": _tools("mysql", "mysql_instances", incoming),
        },
        user,
        group.id,
    )

    assert response.status_code == 201
    skill = LLMSkill.objects.get(name="created-skill")
    stored = _instance(skill, "mysql_instances")
    assert stored["credential_id"] == credential.credential_id
    assert stored["credential_name"] == "库内 MySQL"
    assert stored["credential_actor"] == _editor(user, group)
    assert "password" not in stored
    assert "SEAL-PASSWORD-9f3a" not in json.dumps(skill.tools, ensure_ascii=False)
