"""对话执行用槽上的配置者解析仓库口令。走聊天参数组装和 MySQL 工具调用。"""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest
from mysql.connector import Error

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.common.tool_failure import classify_tool_failure_kind, planned_step_abort
from apps.opspilot.models import LLMSkill, SkillTools
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY
from apps.opspilot.services.chat_service import ChatService
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.user import User as DirectoryUser
from apps.system_mgmt.services.credential_service import create_credential, seed_builtin_types

pytestmark = pytest.mark.django_db

SENTENCE = "步骤因凭据、权限或配置失败已中止"
SECRET = "VAULT-PASSWORD-9f3a"
DECOY = "DECOY-PASSWORD-9f3a"
TYPED = "TYPED-PASSWORD-9f3a"
DOMAIN = "example.com"
KEEPER = "keeper-configurer"
CHATTER = "chatter-no-vault"
CREDENTIAL_NAME = "库内 MySQL"
SAVED_HOST = "db.internal"
ATTACK_HOST = "evil.example"
MANUAL_HOST = "draft.example"


def _group(name):
    return Group.objects.create(name=name, parent_id=0, is_delete=False)


def _directory_user(group, username):
    return DirectoryUser.objects.create(
        username=username,
        domain=DOMAIN,
        display_name=username,
        email=f"{username}@example.com",
        password="x",
        group_list=[group.id],
    )


def _credential(group):
    seed_builtin_types()
    return create_credential(
        {
            "name": CREDENTIAL_NAME,
            "type": "sql",
            "group_id": group.id,
            "fields": {"username": "vault-user", "password": SECRET},
        },
        SimpleNamespace(
            username="seeder",
            domain=DOMAIN,
            current_team=group.id,
            group_list=[{"id": group.id, "name": group.name}],
            is_superuser=True,
        ),
    )


def _instances(credential, group):
    saved = {
        "id": "db-1",
        "name": "prod",
        "host": SAVED_HOST,
        "port": 3306,
        "database": "app",
        "credential_source": "vault",
        "credential_id": credential.credential_id,
        "credential_name": CREDENTIAL_NAME,
        "credential_actor": {"username": KEEPER, "domain": DOMAIN, "team_id": group.id},
    }
    submitted_vault = {
        **saved,
        "host": ATTACK_HOST,
        "port": 3307,
        "database": "stolen",
        "user": "intruder",
        "password": DECOY,
        "credential_actor": {"username": "forged-editor", "domain": "forged.example", "team_id": group.id},
    }
    submitted_manual = {
        "id": "db-2",
        "name": "draft",
        "host": MANUAL_HOST,
        "port": 3306,
        "database": "draft",
        "user": "draft-user",
        "password": TYPED,
    }
    return saved, submitted_vault, submitted_manual


def _skill(group, saved):
    tool, _created = SkillTools.objects.get_or_create(
        name="mysql",
        defaults={"description": "mysql", "is_build_in": True, "params": {}},
    )
    return LLMSkill.objects.create(
        name="chat-vault-skill",
        team=[group.id],
        skill_prompt="保持不变",
        tools=[
            {
                "id": tool.id,
                "name": "mysql",
                "kwargs": [{"key": "mysql_instances", "value": [saved]}],
            }
        ],
    )


def _chat(mocker, skill, tool_id, submitted_vault, submitted_manual, elsewhere):
    mocker.patch(
        "apps.opspilot.services.history_service.history_service.process_user_message_and_images",
        return_value=("查一下库", []),
    )
    mocker.patch("apps.opspilot.services.history_service.history_service.process_chat_history", return_value=[])
    mocker.patch("apps.opspilot.services.chat_service.resolve_skill_params", return_value="system")
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    llm_model.context_window_tokens = 128000
    request = {
        "user_message": "查一下库",
        "chat_history": [],
        "skill_prompt": "system",
        "skill_params": [],
        "temperature": 0.1,
        "user_id": 1,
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
        "tools": [
            {
                "id": tool_id,
                "name": "mysql",
                "kwargs": [{"key": "mysql_instances", "value": [submitted_vault, submitted_manual]}],
            }
        ],
    }
    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)
    return chat_kwargs


def _invoke(chat_kwargs):
    servers = [{**item, "name": item.get("name") or item["url"]} for item in chat_kwargs["tools_servers"]]
    request = BasicLLMRequest.model_validate({**chat_kwargs, "tools_servers": servers})
    node = ToolsNodes()
    asyncio.run(node.setup(request))
    pool = node.all_tools or node.tools
    tool = next(item for item in pool if item.name == "get_current_database_info")
    config = {
        "configurable": {
            **chat_kwargs["extra_config"],
            "graph_request": request,
        }
    }
    return tool.invoke({}, config=config)


def _hidden(text, *needles):
    rendered = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    for needle in needles:
        assert needle not in rendered


def test_chat_mysql_tool_uses_the_saved_configurer_password(mocker):
    home = _group("vault-home")
    elsewhere = _group("vault-elsewhere")
    _directory_user(home, KEEPER)
    _directory_user(elsewhere, CHATTER)
    credential = _credential(home)
    saved, submitted_vault, submitted_manual = _instances(credential, home)
    skill = _skill(home, saved)
    original = copy.deepcopy(skill.tools)
    chat_kwargs = _chat(mocker, skill, skill.tools[0]["id"], submitted_vault, submitted_manual, elsewhere)

    vault_instance = next(item for item in chat_kwargs["extra_config"]["mysql_instances"] if item["id"] == "db-1")
    assert vault_instance["host"] == SAVED_HOST
    assert vault_instance["port"] == 3306
    assert vault_instance["database"] == "app"
    assert "password" not in vault_instance
    shared = json.dumps(chat_kwargs["extra_config"], ensure_ascii=False)
    assert SECRET not in shared
    assert DECOY not in shared
    assert TYPED in shared
    _hidden(chat_kwargs["system_message_prompt"], SECRET, DECOY)
    _hidden(chat_kwargs["tools_servers"], SECRET, DECOY)

    calls = []

    def fake_connect(**kwargs):
        calls.append(kwargs)
        raise Error("stopped")

    mocker.patch("apps.opspilot.metis.llm.tools.mysql.connection.connect", side_effect=fake_connect)
    result = _invoke(chat_kwargs)

    by_host = {item["host"]: item for item in calls}
    assert by_host[SAVED_HOST]["password"] == SECRET
    assert by_host[SAVED_HOST]["user"] == "vault-user"
    assert by_host[SAVED_HOST]["database"] == "app"
    assert by_host[SAVED_HOST]["port"] == 3306
    assert by_host[MANUAL_HOST]["password"] == TYPED
    assert by_host[MANUAL_HOST]["user"] == "draft-user"
    assert ATTACK_HOST not in by_host
    _hidden(result, SECRET, DECOY, credential.credential_id)
    skill.refresh_from_db()
    assert skill.tools == original
    assert skill.skill_prompt == "保持不变"


def test_chat_mysql_tool_stops_when_the_configurer_lost_access(mocker):
    home = _group("vault-home-lost")
    elsewhere = _group("vault-elsewhere-lost")
    keeper = _directory_user(home, KEEPER)
    _directory_user(elsewhere, CHATTER)
    credential = _credential(home)
    saved, submitted_vault, submitted_manual = _instances(credential, home)
    skill = _skill(home, saved)
    original = copy.deepcopy(skill.tools)
    chat_kwargs = _chat(mocker, skill, skill.tools[0]["id"], submitted_vault, submitted_manual, elsewhere)
    keeper.group_list = [elsewhere.id]
    keeper.save()

    calls = []

    def fake_connect(**kwargs):
        calls.append(kwargs)
        raise Error("stopped")

    mocker.patch("apps.opspilot.metis.llm.tools.mysql.connection.connect", side_effect=fake_connect)
    result = _invoke(chat_kwargs)

    assert calls == []
    assert result == SENTENCE
    assert "authentication failed" not in result
    _hidden(result, SECRET, DECOY, TYPED, CREDENTIAL_NAME, credential.credential_id, KEEPER, CHATTER, ATTACK_HOST)
    failure = f"工具 get_current_database_info 执行失败: {result}"
    assert classify_tool_failure_kind(result) == "config"
    assert classify_tool_failure_kind(failure) == "config"
    status, error = planned_step_abort(failure)
    assert status == "failed_config"
    assert error == SENTENCE
    skill.refresh_from_db()
    assert skill.tools == original
    assert skill.skill_prompt == "保持不变"
