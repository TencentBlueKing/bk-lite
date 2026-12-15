"""自定义工具、MCP 和 SSH 的凭据槽。断言调用方看得到的保存、测试和对话结果。"""

import asyncio
import copy
import io
import json
from types import SimpleNamespace

import paramiko
import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.core.utils.ssrf_validator import SSRFError
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.tools.ssh.connection import create_ssh_client
from apps.opspilot.metis.llm.tools.ssh.execute import ssh_execute_command
from apps.opspilot.models import LLMSkill, SkillTools
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY
from apps.opspilot.services.chat_service import ChatService
from apps.opspilot.viewsets.llm_view import LLMViewSet, SkillToolsViewSet
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.user import User as DirectoryUser
from apps.system_mgmt.services.credential_service import create_credential, resolve_credential, seed_builtin_types

pytestmark = pytest.mark.django_db

REJECTED = "当前凭据不可用，请改为手填或另选一份凭据。"
SENTENCE = "步骤因凭据、权限或配置失败已中止"
DOMAIN = "example.com"
KEEPER = "keeper-configurer"
CHATTER = "chatter-no-vault"
FORGED = "forged-editor"
VIEW = "apps.opspilot.viewsets.llm_view"


def _body(response):
    if hasattr(response, "data"):
        return response.data
    return json.loads(response.content.decode("utf-8"))


def _rendered(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _hidden(value, *needles):
    rendered = _rendered(value)
    for needle in needles:
        assert needle not in rendered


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
        user.permission = {"opspilot": {"tool_list-View", "tool_list-Add", "tool_list-Setting"}}
    user.save()
    return user


def _directory_user(group, username):
    return DirectoryUser.objects.create(
        username=username,
        domain=DOMAIN,
        display_name=username,
        email=f"{username}@example.com",
        password="x",
        group_list=[group.id],
    )


def _seeder(group):
    return SimpleNamespace(
        username="seeder",
        domain=DOMAIN,
        current_team=group.id,
        group_list=[{"id": group.id, "name": group.name}],
        is_superuser=True,
    )


def _types():
    seed_builtin_types()


def _credential(group, *, type_key, name, fields):
    _types()
    return create_credential(
        {"name": name, "type": type_key, "group_id": group.id, "fields": fields},
        _seeder(group),
    )


def _actor(username, domain, team_id):
    return {"username": username, "domain": domain, "team_id": team_id}


def _forged_actor():
    return _actor(FORGED, "forged.example", 999)


def _post_tool(data, user, team_id):
    request = APIRequestFactory().post("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return SkillToolsViewSet.as_view({"post": "create"})(request)


def _put_tool(tool, data, user, team_id):
    request = APIRequestFactory().put("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return SkillToolsViewSet.as_view({"put": "update"})(request, pk=tool.id)


def _put_skill(skill, data, user, team_id):
    request = APIRequestFactory().put("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return LLMViewSet.as_view({"put": "update"})(request, pk=skill.id)


def _post_mcp(data, user, team_id):
    request = APIRequestFactory().post("/", data=data, format="json")
    force_authenticate(request, user=user)
    request.COOKIES["current_team"] = str(team_id)
    return SkillToolsViewSet.as_view({"post": "get_mcp_tools"})(request)


def _allow_team(mocker, team_id):
    rules = {"instance": [], "team": [team_id]}
    mocker.patch("apps.core.utils.viewset_utils.get_permission_rules", return_value=rules)
    mocker.patch("apps.core.utils.serializers.get_permission_rules", return_value=rules)


def _token(group, name, secret):
    return _credential(group, type_key="token", name=name, fields={"token": secret})


def _sql(group, name, secret):
    return _credential(group, type_key="sql", name=name, fields={"username": "vault-user", "password": secret})


def _ssh_password(group, name, secret):
    return _credential(
        group,
        type_key="ssh",
        name=name,
        fields={"auth_method": "password", "username": "vault-user", "password": secret},
    )


def _ssh_key(group, name, private_key):
    return _credential(
        group,
        type_key="ssh",
        name=name,
        fields={"auth_method": "key", "username": "vault-user", "private_key": private_key},
    )


def _resolved_fields(credential, group):
    resolved = resolve_credential(credential.credential_id, group.id, _seeder(group))
    return resolved["fields"]


class _SshClient:
    def __init__(self, calls):
        self.calls = calls

    def set_missing_host_key_policy(self, policy):
        return None

    def connect(self, **kwargs):
        self.calls.append(kwargs)

    def close(self):
        return None


def _patch_ssh(mocker):
    calls = []
    mocker.patch(
        "apps.opspilot.metis.llm.tools.ssh.connection.paramiko.SSHClient",
        side_effect=lambda: _SshClient(calls),
    )
    return calls


def _skill_ssh(group, tool):
    return LLMSkill.objects.create(name=f"ssh-skill-{group.id}", team=[group.id], skill_prompt="保持不变", tools=[tool])


def _config(skill, **extra):
    return {"configurable": {"skill_id": skill.id, "locale": "zh-Hans", "group_list": [skill.team[0]], **extra}}


def test_save_vault_auth_token_stores_editor_and_hides_secret(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("mcp-auth-home")
    editor = _user(group, username="mcp-editor", domain="editors.example")
    credential = _token(group, "库内 Token", "VAULT-TOKEN-9f3a")
    typed = "TYPED-TOKEN-9f3a"

    response = _post_tool(
        {
            "name": "mcp-auth-vault",
            "description": "mcp",
            "team": [group.id],
            "params": {
                "url": "https://mcp.example.com/mcp",
                "enable_auth": True,
                "auth_token": typed,
                "credential_source": "vault",
                "credential_id": credential.credential_id,
                "credential_name": "FORGED-NAME",
                "credential_actor": _forged_actor(),
            },
        },
        editor,
        group.id,
    )

    body = _body(response)
    assert response.status_code == 201
    _hidden(body, typed, "VAULT-TOKEN-9f3a", FORGED, "FORGED-NAME")
    saved = SkillTools.objects.get(name="mcp-auth-vault").params
    assert saved["credential_source"] == "vault"
    assert saved["credential_id"] == credential.credential_id
    assert saved["credential_name"] == "库内 Token"
    assert saved["credential_actor"] == _actor(editor.username, editor.domain, group.id)
    assert "auth_token" not in saved


def test_save_manual_auth_token_keeps_secret_and_drops_reference(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("mcp-manual-home")
    editor = _user(group, username="manual-editor", domain="editors.example")
    credential = _token(group, "不用的 Token", "VAULT-TOKEN-9f3a")
    typed = "TYPED-TOKEN-9f3a"

    response = _post_tool(
        {
            "name": "mcp-auth-manual",
            "description": "mcp",
            "team": [group.id],
            "params": {
                "url": "https://mcp.example.com/mcp",
                "enable_auth": True,
                "auth_token": typed,
                "credential_source": "manual",
                "credential_id": credential.credential_id,
                "credential_name": "FORGED-NAME",
                "credential_actor": _forged_actor(),
            },
        },
        editor,
        group.id,
    )

    assert response.status_code == 201
    saved = SkillTools.objects.get(name="mcp-auth-manual").params
    assert saved["auth_token"] == typed
    assert saved["credential_source"] == "manual"
    assert "credential_id" not in saved
    assert "credential_name" not in saved
    assert "credential_actor" not in saved


def test_save_username_and_password_share_one_sql_slot(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("pair-home")
    editor = _user(group, username="pair-editor", domain="editors.example")
    credential = _sql(group, "库内账号", "VAULT-SQL-9f3a")
    typed_user = "typed-user"
    typed_password = "TYPED-SQL-9f3a"

    response = _post_tool(
        {
            "name": "custom-sql-pair",
            "description": "custom",
            "team": [group.id],
            "params": {
                "url": "https://mcp.example.com/mcp",
                "kwargs": [
                    {
                        "key": "username",
                        "type": "text",
                        "value": typed_user,
                        "credential_source": "vault",
                        "credential_id": credential.credential_id,
                        "credential_name": "FORGED-NAME",
                        "credential_actor": _forged_actor(),
                    },
                    {"key": "password", "type": "password", "value": typed_password},
                ],
            },
        },
        editor,
        group.id,
    )

    assert response.status_code == 201
    _hidden(_body(response), typed_user, typed_password, "VAULT-SQL-9f3a", FORGED, "FORGED-NAME")
    kwargs = SkillTools.objects.get(name="custom-sql-pair").params["kwargs"]
    username = next(item for item in kwargs if item["key"] == "username")
    password = next(item for item in kwargs if item["key"] == "password")
    assert "value" not in username
    assert "value" not in password
    assert "credential_id" not in username
    assert password["credential_id"] == credential.credential_id
    assert password["credential_name"] == "库内账号"
    assert password["credential_actor"] == _actor(editor.username, editor.domain, group.id)
    assert [item.get("credential_id") for item in kwargs].count(credential.credential_id) == 1


def test_save_unrelated_secrets_keep_separate_token_slots(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("multi-home")
    editor = _user(group, username="multi-editor", domain="editors.example")
    first = _token(group, "钩子 Token", "VAULT-HOOK-9f3a")
    second = _token(group, "接口 Token", "VAULT-API-9f3a")

    response = _post_tool(
        {
            "name": "custom-two-tokens",
            "description": "custom",
            "team": [group.id],
            "params": {
                "kwargs": [
                    {
                        "key": "hook_secret",
                        "type": "password",
                        "value": "TYPED-HOOK",
                        "credential_source": "vault",
                        "credential_id": first.credential_id,
                        "credential_actor": _forged_actor(),
                    },
                    {
                        "key": "api_token",
                        "type": "password",
                        "value": "TYPED-API",
                        "credential_source": "vault",
                        "credential_id": second.credential_id,
                        "credential_actor": _forged_actor(),
                    },
                ]
            },
        },
        editor,
        group.id,
    )

    assert response.status_code == 201
    _hidden(_body(response), "TYPED-HOOK", "TYPED-API", "VAULT-HOOK-9f3a", "VAULT-API-9f3a")
    saved = {item["key"]: item for item in SkillTools.objects.get(name="custom-two-tokens").params["kwargs"]}
    assert saved["hook_secret"]["credential_id"] == first.credential_id
    assert saved["api_token"]["credential_id"] == second.credential_id
    assert saved["hook_secret"]["credential_name"] == "钩子 Token"
    assert saved["api_token"]["credential_name"] == "接口 Token"
    assert "value" not in saved["hook_secret"]
    assert "value" not in saved["api_token"]


def test_save_rejects_unusable_or_mismatched_credential(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    home = _group("reject-home")
    other = _group("reject-other")
    outsider = _user(home, username="outsider-editor", domain="out.example", superuser=False, groups=[{"id": home.id, "name": home.name}])
    _allow_team(mocker, home.id)
    credential = _token(other, "别人的 Token", "VAULT-TOKEN-9f3a")
    tool = SkillTools.objects.create(
        name="custom-reject",
        description="before",
        team=[home.id],
        params={"url": "https://mcp.example.com/mcp", "auth_token": "KEEP-ME"},
    )
    original = copy.deepcopy(tool.params)

    denied = _put_tool(
        tool,
        {
            "name": "custom-reject",
            "description": "should-not-change",
            "team": [home.id],
            "params": {
                "url": "https://mcp.example.com/mcp",
                "auth_token": "TYPED-TOKEN-9f3a",
                "credential_source": "vault",
                "credential_id": credential.credential_id,
                "credential_actor": _actor(outsider.username, outsider.domain, home.id),
            },
        },
        outsider,
        home.id,
    )
    denied_body = _body(denied)
    assert denied_body["result"] is False
    assert denied_body["message"] == REJECTED
    _hidden(denied_body, "VAULT-TOKEN-9f3a", "TYPED-TOKEN-9f3a", credential.credential_id)
    tool.refresh_from_db()
    assert tool.params == original
    assert tool.description == "before"

    mismatch = _sql(home, "账号不是 Token", "VAULT-SQL-9f3a")
    editor = _user(home, username="type-editor", domain="editors.example")
    mismatched = _put_tool(
        tool,
        {
            "name": "custom-reject",
            "description": "should-not-change",
            "team": [home.id],
            "params": {
                "auth_token": "TYPED-TOKEN-9f3a",
                "credential_source": "vault",
                "credential_id": mismatch.credential_id,
                "credential_actor": _forged_actor(),
            },
        },
        editor,
        home.id,
    )
    mismatched_body = _body(mismatched)
    assert mismatched_body["result"] is False
    assert mismatched_body["message"] == REJECTED
    tool.refresh_from_db()
    assert tool.params == original


def test_update_without_params_keeps_slot_when_editor_cannot_use_it(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    home = _group("keep-home")
    other = _group("keep-other")
    outsider = _user(home, username="keep-editor", domain="out.example", superuser=False, groups=[{"id": home.id, "name": home.name}])
    _allow_team(mocker, home.id)
    credential = _token(other, "别人的 Token", "VAULT-TOKEN-9f3a")
    params = {
        "url": "https://mcp.example.com/mcp",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": "别人的 Token",
        "credential_actor": _actor(KEEPER, DOMAIN, other.id),
    }
    tool = SkillTools.objects.create(name="custom-keep", description="before", team=[home.id], params=params)

    response = _put_tool(
        tool,
        {"name": "custom-keep", "description": "after", "team": [home.id]},
        outsider,
        home.id,
    )

    assert response.status_code == 200
    tool.refresh_from_db()
    assert tool.description == "after"
    assert tool.params == params


def test_mcp_probe_resolves_after_ssrf_and_rejects_without_connecting(mocker):
    group = _group("probe-home")
    editor = _user(group, username="probe-editor", domain="editors.example")
    credential = _token(group, "库内 Token", "VAULT-TOKEN-9f3a")
    decoy = "DECOY-TOKEN-9f3a"
    order = []
    captured = []

    def validate(url):
        order.append("ssrf")
        if "127.0.0.1" in url:
            raise SSRFError("loopback")

    def cached(url, token, transport):
        order.append(("cache", token))
        return None

    class FakeClient:
        def __init__(self, **kwargs):
            order.append("client")
            captured.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get_tools(self):
            return [{"name": "ping", "description": "ok"}]

    mocker.patch(f"{VIEW}.SSRFValidator.validate", side_effect=validate)
    mocker.patch(f"{VIEW}.get_cached_mcp_tools", side_effect=cached)
    mocker.patch(f"{VIEW}.set_cached_mcp_tools")
    mocker.patch(f"{VIEW}.MCPClient", FakeClient)
    before = SkillTools.objects.count()

    response = _post_mcp(
        {
            "server_url": "https://mcp.example.com/mcp",
            "enable_auth": True,
            "auth_token": decoy,
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "FORGED-NAME",
            "credential_actor": _forged_actor(),
        },
        editor,
        group.id,
    )

    body = _body(response)
    assert body["result"] is True
    assert order == ["ssrf", ("cache", "VAULT-TOKEN-9f3a"), "client"]
    assert captured[0]["auth_token"] == "VAULT-TOKEN-9f3a"
    assert captured[0]["enable_auth"] is True
    _hidden(body, decoy, "VAULT-TOKEN-9f3a", credential.credential_id)
    assert SkillTools.objects.count() == before

    order.clear()
    captured.clear()
    denied = _post_mcp(
        {
            "server_url": "https://mcp.example.com/mcp",
            "enable_auth": True,
            "auth_token": decoy,
            "credential_source": "vault",
            "credential_id": "missing-credential",
            "credential_actor": _actor(editor.username, editor.domain, group.id),
        },
        editor,
        group.id,
    )
    denied_body = _body(denied)
    assert denied_body["result"] is False
    assert denied_body["message"] == REJECTED
    assert order == ["ssrf"]
    assert captured == []
    _hidden(denied_body, decoy)

    blocked = _post_mcp(
        {
            "server_url": "http://127.0.0.1/mcp",
            "enable_auth": True,
            "auth_token": decoy,
            "credential_source": "vault",
            "credential_id": "missing-credential",
            "credential_actor": _actor(editor.username, editor.domain, group.id),
        },
        editor,
        group.id,
    )
    blocked_body = _body(blocked)
    assert blocked_body["result"] is False
    assert blocked_body["message"] != REJECTED
    assert REJECTED not in blocked_body["message"]
    assert captured == []


def _chat_ready(mocker):
    mocker.patch(
        "apps.opspilot.services.history_service.history_service.process_user_message_and_images",
        return_value=("查一下", []),
    )
    mocker.patch("apps.opspilot.services.history_service.history_service.process_chat_history", return_value=[])
    mocker.patch("apps.opspilot.services.chat_service.resolve_skill_params", return_value="system")


def _llm():
    model = SimpleNamespace(
        openai_api_base="https://example.com/v1",
        openai_api_key="key",
        model_name="gpt-4o",
        protocol_type="openai",
        vendor_id=None,
        context_window_tokens=128000,
    )
    return model


def _chat_request(skill, tool, elsewhere):
    return {
        "user_message": "查一下",
        "chat_history": [],
        "skill_prompt": "system",
        "skill_params": [],
        "temperature": 0.1,
        "user_id": "1",
        "enable_rag": False,
        "enable_rag_knowledge_source": False,
        "skill_type": 1,
        "locale": "zh-Hans",
        "skill_id": skill.id,
        CALLER_IDENTITY_CONFIG_KEY: {
            "username": CHATTER,
            "domain": DOMAIN,
            "team_id": elsewhere.id,
            "include_children": False,
        },
        "tools": [{"id": tool.id, "name": tool.name, "kwargs": [{"key": "auth_token", "value": "DECOY-TOKEN-9f3a"}]}],
    }


def _setup_chat(chat_kwargs, client):
    servers = [{**item, "name": item.get("name") or item["url"]} for item in chat_kwargs["tools_servers"]]
    request = BasicLLMRequest.model_validate({**chat_kwargs, "tools_servers": servers})
    node = ToolsNodes()
    asyncio.run(node.setup(request))
    return node, client.configs


class _McpClient:
    configs = []

    def __init__(self, config):
        self.__class__.configs.append(config)

    async def get_tools(self):
        return []


@pytest.mark.django_db(transaction=True)
def test_chat_mcp_uses_saved_configurer_without_vault_permission(mocker):
    _chat_ready(mocker)
    home = _group("chat-mcp-home")
    elsewhere = _group("chat-mcp-elsewhere")
    _directory_user(home, KEEPER)
    _directory_user(elsewhere, CHATTER)
    auth = _token(home, "库内 Token", "VAULT-TOKEN-9f3a")
    other = _token(home, "另一个 Token", "VAULT-OTHER-9f3a")
    params = {
        "name": "ticket-vault",
        "url": "https://mcp.example.com/mcp",
        "transport": "streamable_http",
        "enable_auth": True,
        "credential_source": "vault",
        "credential_id": auth.credential_id,
        "credential_name": "库内 Token",
        "credential_actor": _actor(KEEPER, DOMAIN, home.id),
        "kwargs": [
            {
                "key": "hook_secret",
                "type": "password",
                "credential_source": "vault",
                "credential_id": other.credential_id,
                "credential_name": "另一个 Token",
                "credential_actor": _actor(KEEPER, DOMAIN, home.id),
            }
        ],
    }
    tool = SkillTools.objects.create(name="ticket-vault", description="mcp", team=[home.id], params=params)
    skill = LLMSkill.objects.create(
        name="mcp-chat-skill",
        team=[home.id],
        skill_prompt="保持不变",
        tools=[{"id": tool.id, "name": tool.name}],
    )
    original = copy.deepcopy(tool.params)
    _McpClient.configs = []
    mocker.patch("apps.opspilot.metis.llm.chain.node.MultiServerMCPClient", _McpClient)
    chat_kwargs = ChatService.format_chat_server_kwargs(_chat_request(skill, tool, elsewhere), _llm())[0]
    _hidden(chat_kwargs["tools_servers"], "VAULT-TOKEN-9f3a", "VAULT-OTHER-9f3a", auth.credential_id, other.credential_id)
    _hidden(chat_kwargs["extra_config"], "VAULT-TOKEN-9f3a", "VAULT-OTHER-9f3a")

    node, configs = _setup_chat(chat_kwargs, _McpClient)

    header = configs[0]["ticket-vault"]["headers"]["Authorization"]
    assert header == "VAULT-TOKEN-9f3a"
    _hidden(configs, "VAULT-OTHER-9f3a", "DECOY-TOKEN-9f3a")
    tool.refresh_from_db()
    skill.refresh_from_db()
    assert tool.params == original
    assert header not in _rendered(chat_kwargs["tools_servers"])


@pytest.mark.django_db(transaction=True)
def test_chat_mcp_stops_when_configurer_lost_access_or_slot_type_mismatches(mocker):
    _chat_ready(mocker)
    home = _group("chat-mcp-lost-home")
    elsewhere = _group("chat-mcp-lost-elsewhere")
    keeper = _directory_user(home, KEEPER)
    _directory_user(elsewhere, CHATTER)
    auth = _token(home, "库内 Token", "VAULT-TOKEN-9f3a")
    params = {
        "name": "ticket-lost",
        "url": "https://mcp.example.com/mcp",
        "enable_auth": True,
        "credential_source": "vault",
        "credential_id": auth.credential_id,
        "credential_name": "库内 Token",
        "credential_actor": _actor(KEEPER, DOMAIN, home.id),
    }
    tool = SkillTools.objects.create(name="ticket-lost", description="mcp", team=[home.id], params=params)
    skill = LLMSkill.objects.create(name="mcp-lost-skill", team=[home.id], skill_prompt="保持不变", tools=[{"id": tool.id, "name": tool.name}])
    original = copy.deepcopy(tool.params)
    keeper.group_list = [elsewhere.id]
    keeper.save()
    _McpClient.configs = []
    mocker.patch("apps.opspilot.metis.llm.chain.node.MultiServerMCPClient", _McpClient)
    chat_kwargs = ChatService.format_chat_server_kwargs(_chat_request(skill, tool, elsewhere), _llm())[0]

    node, configs = _setup_chat(chat_kwargs, _McpClient)
    stub = next(item for item in node.tools if item.name.endswith("_credential_stop"))

    assert configs == []
    assert stub.invoke({}) == SENTENCE
    _hidden(stub.invoke({}), "VAULT-TOKEN-9f3a", auth.credential_id, "库内 Token", KEEPER)
    tool.refresh_from_db()
    assert tool.params == original

    mismatch = _sql(home, "账号不是 Token", "VAULT-SQL-9f3a")
    params["kwargs"] = [
        {
            "key": "hook_secret",
            "type": "password",
            "credential_source": "vault",
            "credential_id": mismatch.credential_id,
            "credential_name": "账号不是 Token",
            "credential_actor": _actor(KEEPER, DOMAIN, home.id),
        }
    ]
    tool.params = params
    tool.save(update_fields=["params"])
    keeper.group_list = [home.id]
    keeper.save()
    _McpClient.configs = []
    chat_kwargs = ChatService.format_chat_server_kwargs(_chat_request(skill, tool, elsewhere), _llm())[0]
    node, configs = _setup_chat(chat_kwargs, _McpClient)
    stub = next(item for item in node.tools if item.name.endswith("_credential_stop"))
    assert configs == []
    assert stub.invoke({}) == SENTENCE
    _hidden(stub.invoke({}), "VAULT-TOKEN-9f3a", "VAULT-SQL-9f3a")


def test_save_ssh_vault_drops_password_and_key_but_keeps_path(mocker):
    mocker.patch(f"{VIEW}.log_operation")
    group = _group("ssh-save-home")
    editor = _user(group, username="ssh-editor", domain="editors.example")
    credential = _ssh_password(group, "库内 SSH", "VAULT-SSH-9f3a")
    skill = LLMSkill.objects.create(name="ssh-save-skill", team=[group.id], skill_prompt="保持不变", tools=[])
    typed_password = "TYPED-SSH-9f3a"
    typed_key = "TYPED-KEY-9f3a"

    response = _put_skill(
        skill,
        {
            "name": skill.name,
            "team": [group.id],
            "tools": [
                {
                    "id": 8,
                    "name": "ssh",
                    "kwargs": [
                        {"key": "ssh_port", "value": 22},
                        {"key": "ssh_key_path", "value": "/tmp/unused-key"},
                        {"key": "password", "value": typed_password},
                        {"key": "private_key", "value": typed_key},
                        {"key": "credential_source", "value": "vault"},
                        {"key": "credential_id", "value": credential.credential_id},
                        {"key": "credential_name", "value": "FORGED-NAME"},
                        {"key": "credential_actor", "value": _forged_actor()},
                    ],
                }
            ],
        },
        editor,
        group.id,
    )

    assert _body(response)["result"] is True
    _hidden(_body(response), typed_password, typed_key, "VAULT-SSH-9f3a")
    skill.refresh_from_db()
    saved = skill.tools[0]
    keys = [item.get("key") for item in saved["kwargs"]]
    assert "password" not in keys
    assert "private_key" not in keys
    assert {"key": "ssh_key_path", "value": "/tmp/unused-key"} in saved["kwargs"]
    assert saved["credential_id"] == credential.credential_id
    assert saved["credential_name"] == "库内 SSH"
    assert saved["credential_actor"] == _actor(editor.username, editor.domain, group.id)
    _hidden(saved, typed_password, typed_key, "VAULT-SSH-9f3a", FORGED)


def test_ssh_vault_uses_saved_password_and_does_not_write_the_call_password(mocker):
    home = _group("ssh-use-home")
    _directory_user(home, KEEPER)
    credential = _ssh_password(home, "库内 SSH", "VAULT-SSH-9f3a")
    before = _resolved_fields(credential, home)
    skill = _skill_ssh(
        home,
        {
            "name": "ssh",
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "库内 SSH",
            "credential_actor": _actor(KEEPER, DOMAIN, home.id),
            "kwargs": [{"key": "ssh_key_path", "value": "/tmp/unused-key"}],
        },
    )
    original = copy.deepcopy(skill.tools)
    calls = _patch_ssh(mocker)

    create_ssh_client(
        "10.1.1.8",
        "intruder",
        password="MODEL-PASSWORD-9f3a",
        private_key_path="/no/such/key",
        config=_config(skill),
    )

    assert calls[0]["username"] == "vault-user"
    assert calls[0]["password"] == "VAULT-SSH-9f3a"
    assert calls[0]["look_for_keys"] is False
    assert "pkey" not in calls[0]
    assert _resolved_fields(credential, home) == before
    assert before["password"] == "VAULT-SSH-9f3a"
    skill.refresh_from_db()
    assert skill.tools == original


def test_ssh_vault_key_ignores_stored_path_and_call_password(mocker):
    home = _group("ssh-key-home")
    _directory_user(home, KEEPER)
    key = paramiko.RSAKey.generate(1024)
    buffer = io.StringIO()
    key.write_private_key(buffer)
    credential = _ssh_key(home, "库内私钥", buffer.getvalue())
    skill = _skill_ssh(
        home,
        {
            "name": "ssh",
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "库内私钥",
            "credential_actor": _actor(KEEPER, DOMAIN, home.id),
            "kwargs": [{"key": "ssh_key_path", "value": "/tmp/unused-key"}],
        },
    )
    calls = _patch_ssh(mocker)

    create_ssh_client("10.1.1.9", "intruder", password="MODEL-PASSWORD-9f3a", private_key_path="/no/such/key", config=_config(skill))

    assert calls[0]["username"] == "vault-user"
    assert calls[0]["pkey"].get_base64() == key.get_base64()
    assert "password" not in calls[0]
    assert calls[0]["look_for_keys"] is False


def test_ssh_manual_keeps_call_password_and_forged_vault_stops(mocker):
    home = _group("ssh-manual-home")
    _directory_user(home, KEEPER)
    credential = _ssh_password(home, "库内 SSH", "VAULT-SSH-9f3a")
    skill = _skill_ssh(
        home,
        {
            "name": "ssh",
            "credential_source": "manual",
            "kwargs": [{"key": "ssh_key_path", "value": "/tmp/manual-key"}, {"key": "password", "value": "SAVED-MANUAL-9f3a"}],
        },
    )
    calls = _patch_ssh(mocker)
    create_ssh_client("10.1.1.10", "manual-user", password="CALL-PASSWORD-9f3a", config=_config(skill))
    assert calls[0]["username"] == "manual-user"
    assert calls[0]["password"] == "CALL-PASSWORD-9f3a"

    calls.clear()
    result = ssh_execute_command.invoke(
        {"host": "10.1.1.10", "username": "manual-user", "command": "whoami", "password": "CALL-PASSWORD-9f3a"},
        config=_config(
            skill,
            credential_source="vault",
            credential_id=credential.credential_id,
            credential_name="库内 SSH",
            credential_actor=_actor(KEEPER, DOMAIN, home.id),
        ),
    )
    assert result == SENTENCE
    assert calls == []


def test_ssh_host_check_runs_before_vault_lookup_and_connect(mocker):
    home = _group("ssh-host-home")
    elsewhere = _group("ssh-host-elsewhere")
    keeper = _directory_user(home, KEEPER)
    credential = _ssh_password(home, "库内 SSH", "VAULT-SSH-9f3a")
    skill = _skill_ssh(
        home,
        {
            "name": "ssh",
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "库内 SSH",
            "credential_actor": _actor(KEEPER, DOMAIN, home.id),
            "kwargs": [{"key": "ssh_key_path", "value": "/tmp/unused-key"}],
        },
    )
    keeper.group_list = [elsewhere.id]
    keeper.save()
    calls = _patch_ssh(mocker)

    with pytest.raises(ValueError, match="主机地址格式无效"):
        create_ssh_client("-", "root", password="MODEL-PASSWORD-9f3a", config=_config(skill))
    assert calls == []

    result = ssh_execute_command.invoke(
        {"host": "10.1.1.11", "username": "intruder", "command": "whoami", "password": "MODEL-PASSWORD-9f3a"},
        config=_config(skill),
    )
    assert result == SENTENCE
    assert calls == []
    assert "VAULT-SSH-9f3a" not in result


def test_ssh_unreadable_private_key_stops_without_connecting_or_echoing_the_key(mocker):
    home = _group("ssh-bad-key-home")
    _directory_user(home, KEEPER)
    credential = _ssh_key(home, "坏私钥", "not-a-private-key")
    skill = _skill_ssh(
        home,
        {
            "name": "ssh",
            "credential_source": "vault",
            "credential_id": credential.credential_id,
            "credential_name": "坏私钥",
            "credential_actor": _actor(KEEPER, DOMAIN, home.id),
            "kwargs": [],
        },
    )
    calls = _patch_ssh(mocker)

    result = ssh_execute_command.invoke(
        {"host": "10.1.1.12", "username": "intruder", "command": "whoami", "password": "MODEL-PASSWORD-9f3a"},
        config=_config(skill),
    )

    assert result == SENTENCE
    assert calls == []
    assert "not-a-private-key" not in result
