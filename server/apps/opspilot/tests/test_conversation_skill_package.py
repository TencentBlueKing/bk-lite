"""对话确认后新建技能包：只认确认卡。写入后询问是否加到当前智能体。"""

import asyncio
import logging
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import override_settings
from langchain_core.messages import AIMessage

from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, enforce_prepare_conversation_skill_package
from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin
from apps.opspilot.metis.llm.middleware.conversation_skill_package import ConversationSkillPackageMiddleware
from apps.opspilot.models import LLMSkill, SkillPackage
from apps.opspilot.services.conversation_skill_package import (
    AUTHORING_EXTRA_KEY,
    AUTHORING_PROMPT_SUFFIX,
    PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
    authoring_context,
    prepare_conversation_skill_package,
    publish_conversation_skill_package_choice,
    try_commit_conversation_skill_package,
    user_can_add_skill_package,
    user_requested_skill_package,
)
from apps.opspilot.services.skill_package.runtime import hydrate_skill_packages
from apps.opspilot.utils import agui_chat
from apps.opspilot.utils.pending_question import (
    PENDING_QUESTION_PREFIX,
    PENDING_QUESTION_TTL_SECONDS,
    TERMINAL_CHOICE_METADATA,
    messages_include_terminal_choice,
    peek_pending_question,
)

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "conversation-skill-package-tests",
    }
}
_BODY = "步骤：\n1. 查看磁盘剩余空间\nSECRET_BODY_SENTINEL\n完成：用户看到剩余空间。"


@pytest.fixture(autouse=True)
def _locmem_cache():
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def _package_root(tmp_path, monkeypatch):
    root = tmp_path / "skill-packages"
    root.mkdir()
    monkeypatch.setattr("apps.opspilot.services.conversation_skill_package.DEFAULT_SKILL_PACKAGE_ROOT", root)
    return root


def _user(**overrides):
    payload = {
        "username": "alice",
        "id": 7,
        "domain": "example.com",
        "is_superuser": False,
        "is_authenticated": True,
        "permission": {"opspilot": {"tool_list-Add"}},
    }
    payload.update(overrides)
    return SimpleNamespace(**payload)


def _request(skill, message, authoring, history=None, thread_id="thread-1"):
    return SimpleNamespace(
        extra_config={
            "skill_id": skill.id,
            "conversation_key": f"thread:{thread_id}",
            "thread_id": thread_id,
            AUTHORING_EXTRA_KEY: authoring,
        },
        user_message=message,
        chat_history=history or [],
        thread_id=thread_id,
    )


def _config(request):
    return {
        "configurable": {
            "thread_id": request.thread_id,
            "graph_request": request,
            "execution_id": "exec-1",
            "node_id": "skill_test",
        }
    }


def _skill(**overrides):
    payload = {"name": "agent", "team": [3, 8], "skill_packages": ["keep-me"]}
    payload.update(overrides)
    return LLMSkill.objects.create(**payload)


def _issue(skill, authoring=None, message="请把查磁盘做成技能包", **fields):
    authoring = authoring if authoring is not None else authoring_context(_user(), "skill_test")
    request = _request(skill, message, authoring, history=fields.pop("history", None), thread_id=fields.pop("thread_id", "thread-1"))
    prepared = prepare_conversation_skill_package(
        name=fields.get("name", "查磁盘"),
        description=fields.get("description", "磁盘快满时使用"),
        triggers=fields.get("triggers", ["磁盘", "磁盘", "空间"]),
        skill_markdown=fields.get("skill_markdown", _BODY),
        files=fields.get("files"),
        graph_request=request,
        config=_config(request),
    )
    if prepared.get("ok"):
        publish_conversation_skill_package_choice(
            prepared,
            graph_request=request,
            config=_config(request),
            messages=[],
            tool_call_id="call-draft",
        )
    return prepared, request


def _confirm_params(skill, draft, **overrides):
    params = {
        "thread_id": "thread-1",
        "skill_id": skill.id,
        "choice_id": draft["choice_id"],
        "choice_option": "确认写入",
        "group": 99,
        "user_message": "确认写入",
        AUTHORING_EXTRA_KEY: authoring_context(_user(), "skill_test"),
    }
    params.update(overrides)
    return params


def test_explicit_request_ignores_assistant_and_prompt():
    assert user_requested_skill_package("请把这个做成技能包") is True
    assert user_requested_skill_package("https://github.com/CDataSoftware/active-directory-mcp-server-by-cdata 帮我把这个做成一个技能包") is True
    assert user_requested_skill_package("做成个技能包") is True
    assert user_requested_skill_package("把这个仓库变成技能包") is True
    assert user_requested_skill_package("帮我做个技能包") is True
    assert user_requested_skill_package("我想要一个技能包") is True
    assert user_requested_skill_package("不要做成技能包") is False
    assert user_requested_skill_package("你好") is False
    assert user_requested_skill_package("名称叫查磁盘", [{"event": "user", "message": "做成技能"}]) is True
    assert user_requested_skill_package("你好", [{"event": "bot", "message": "要不要做成技能包"}]) is False
    assert user_can_add_skill_package(SimpleNamespace(id=None, username="im", is_authenticated=True)) is False
    assert user_can_add_skill_package(_user(permission={"opspilot": set()})) is False
    assert user_can_add_skill_package(_user(is_superuser=True, permission={})) is True


def test_planner_adds_tool_only_when_user_asked():
    empty = ToolExecutionPlan(goal="hi", steps=[])
    names = {PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL}
    asked = enforce_prepare_conversation_skill_package(empty, names, user_message="请做成技能包")
    assert asked.steps[0].tools == [PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL]
    assert enforce_prepare_conversation_skill_package(empty, names, user_message="你好").steps == []
    prompt_only = enforce_prepare_conversation_skill_package(
        empty,
        names,
        user_message="你好",
        conversation_messages=[SimpleNamespace(type="system", content=AUTHORING_PROMPT_SUFFIX)],
    )
    assert prompt_only.steps == []
    tool = SimpleNamespace(name=PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL)
    assert DeepAgentAssemblyMixin._skill_package_request_needs_planner([tool], "你好") is False
    assert DeepAgentAssemblyMixin._skill_package_request_needs_planner([tool], "做成技能包") is True
    assert DeepAgentAssemblyMixin._skill_package_request_needs_planner([tool], "帮我把这个做成一个技能包") is True
    assert DeepAgentAssemblyMixin._business_tool_names([tool]) == []


@pytest.mark.django_db
def test_confirm_creates_enabled_package_without_selecting_it(caplog, monkeypatch):
    skill = _skill()
    SkillPackage.objects.create(
        package_id="already",
        name="查磁盘",
        domain="example.com",
        team=[8],
        skill_markdown="old",
        triggers=["旧"],
    )
    caplog.set_level(logging.INFO, logger="opspilot")
    prepared, _request = _issue(skill)
    assert prepared["ok"] is True
    assert "再增加一条" in prepared["text"]
    assert "SECRET_BODY_SENTINEL" not in prepared["text"]
    assert "SECRET_BODY_SENTINEL" not in prepared["description"]
    assert "何时使用" not in prepared["text"]
    assert "要写入「查磁盘」" in prepared["text"]
    pending = peek_pending_question("thread:thread-1")
    draft = pending["skill_package_draft"]
    assert draft["triggers"] == ["磁盘", "空间"]
    assert draft["skill_markdown"] == _BODY

    reply = try_commit_conversation_skill_package(_confirm_params(skill, draft))
    created = SkillPackage.objects.exclude(package_id="already").get()
    skill.refresh_from_db()

    assert "已写入技能包" in reply["reply"]
    assert "刷新" not in reply["reply"]
    assert reply["catalog"]["attached"] is False
    assert reply["catalog"]["package_id"] == created.package_id
    assert created.name == "查磁盘"
    assert created.is_enabled is True
    assert created.is_build_in is False
    assert created.source_type == "conversation"
    assert created.version == "0.1.0"
    assert created.required_tools == []
    extracted = Path(created.storage_path) / "extracted"
    assert (extracted / "SKILL.md").read_text(encoding="utf-8") == _BODY
    assert "这份没有脚本" not in prepared["text"]
    assert not (extracted / "scripts").exists()
    assert created.team == [3, 8]
    assert created.package_id != "查磁盘"
    assert created.domain == "example.com"
    assert created.created_by == "alice"
    assert skill.skill_packages == ["keep-me"]
    assert created.skill_markdown == _BODY
    # 测试事务里 close_old_connections 会换一条看不见未提交数据的连接。
    monkeypatch.setattr(
        "apps.opspilot.services.skill_package.runtime.run_with_db_cleanup",
        lambda func, *args, **kwargs: func(*args, **kwargs),
    )
    hydrated = hydrate_skill_packages([{"id": created.id, "name": created.name}])
    assert hydrated[0]["skill_markdown"] == _BODY
    assert hydrated[0]["extracted_root"] == extracted
    rendered = "\n".join(record.getMessage() for record in caplog.records if record.name == "opspilot")
    assert "event=conversation_skill_package_saved" in rendered
    assert "SECRET_BODY_SENTINEL" not in rendered
    assert _BODY not in rendered


@pytest.mark.django_db
def test_confirm_writes_scripts_and_references():
    skill = _skill()
    files = [
        {"path": "scripts/check.py", "content": "import shutil\n"},
        {"path": "requirements.txt", "content": ""},
        {"path": "references/rule.md", "content": "剩余低于 10% 要告警"},
    ]
    prepared, _request = _issue(skill, files=files)
    assert prepared["ok"] is True
    paths = [item["path"] for item in prepared["draft"]["files"]]
    assert "scripts/check.py" in paths
    assert "requirements.txt" in paths
    assert "scripts/check.py" in prepared["text"]
    assert "import shutil" not in prepared["text"]
    assert "包含脚本。" in prepared["text"]
    assert "包含依赖清单。" in prepared["text"]
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    try_commit_conversation_skill_package(_confirm_params(skill, draft))
    created = SkillPackage.objects.get()
    extracted = Path(created.storage_path) / "extracted"
    assert (extracted / "scripts" / "check.py").read_text(encoding="utf-8") == "import shutil\n"
    assert "scripts/check.py" in (extracted / "SKILL.md").read_text(encoding="utf-8")
    assert "SECRET_BODY_SENTINEL" in (extracted / "SKILL.md").read_text(encoding="utf-8")
    assert (extracted / "requirements.txt").read_text(encoding="utf-8") == ""
    assert (extracted / "references" / "rule.md").read_text(encoding="utf-8") == "剩余低于 10% 要告警"
    entry = (extracted / "scripts" / "bklite_entry.py").read_text(encoding="utf-8")
    from apps.opspilot.services.conversation_skill_package import DEFAULT_SKILL_PACKAGE_ROOT
    from apps.opspilot.services.skill_package.importer import DEFAULT_SKILL_PACKAGE_ROOT as installed_root
    from apps.opspilot.services.skill_package.skill_deps import server_root

    assert "run_skill_entry" in entry
    assert str(server_root()) not in entry
    assert str(installed_root.resolve()) not in entry
    assert str(DEFAULT_SKILL_PACKAGE_ROOT.resolve()) not in entry
    assert str(Path(created.storage_path).resolve()) not in entry
    assert not (extracted / "deps").exists()
    import os
    import subprocess
    import sys

    completed = subprocess.run(
        [sys.executable, str(extracted / "scripts" / "bklite_entry.py")],
        cwd=extracted,
        env={
            **os.environ,
            "BKLITE_SERVER_ROOT": str(server_root()),
            "BKLITE_SKILL_DEPS": str(Path(created.storage_path) / "deps"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    skill.refresh_from_db()
    assert skill.skill_packages == ["keep-me"]


@pytest.mark.django_db
def test_rejects_script_without_requirements_and_unsafe_files():
    skill = _skill()
    missing, _request = _issue(skill, files=[{"path": "scripts/check.py", "content": "print(1)\n"}])
    assert missing["ok"] is False
    assert "requirements.txt" in missing["text"]

    escaped, _request = _issue(skill, files=[{"path": "../check.py", "content": "print(1)\n"}], thread_id="thread-escape")
    assert escaped["ok"] is False
    assert "不允许" in escaped["text"]

    secret, _request = _issue(skill, files=[{"path": "references/.env", "content": "TOKEN=1"}], thread_id="thread-secret")
    assert secret["ok"] is False
    assert "密钥" in secret["text"]
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_rejects_a_script_the_server_cannot_run():
    skill = _skill()
    undeclared, _request = _issue(
        skill,
        files=[
            {"path": "scripts/check.py", "content": "import requests\n"},
            {"path": "requirements.txt", "content": "# none\n"},
        ],
    )
    assert undeclared["ok"] is False
    assert "requests" in undeclared["text"]
    assert "确认写入" not in undeclared.get("options", [])

    foreign, _request = _issue(
        skill,
        files=[
            {"path": "scripts/check.py", "content": "import subprocess\nsubprocess.run(['java', '-version'])\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
        thread_id="thread-foreign",
    )
    assert foreign["ok"] is False
    assert "subprocess.run" in foreign["text"]
    assert "确认写入" not in foreign.get("options", [])

    for thread_id, source, snippet in (
        ("thread-curl", 'import os\nos.system("curl https://example.invalid/x")\n', "os.system"),
        ("thread-bash", 'import subprocess\nsubprocess.run(["bash", "-c", "true"])\n', "subprocess.run"),
        ("thread-popen", 'import os\nos.popen("ls")\n', "os.popen"),
        ("thread-exec", 'import os\nos.execv("/bin/echo", ["echo"])\n', "os.execv"),
    ):
        blocked, _request = _issue(
            skill,
            files=[
                {"path": "scripts/check.py", "content": source},
                {"path": "requirements.txt", "content": "\n"},
            ],
            thread_id=thread_id,
        )
        assert blocked["ok"] is False
        assert snippet in blocked["text"]
        assert "确认写入" not in blocked.get("options", [])

    broken, _request = _issue(
        skill,
        files=[
            {"path": "scripts/check.py", "content": "def run(\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
        thread_id="thread-broken",
    )
    assert broken["ok"] is False
    assert "无法解析" in broken["text"]
    assert SkillPackage.objects.count() == 0
    skill = _skill()
    prepared, _request = _issue(skill, skill_markdown="x" * (20 * 1024 * 1024 + 1))
    assert prepared["ok"] is False
    assert "20 MB" in prepared["text"]
    assert "字节" in prepared["text"]
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_skill_session_confirm_uses_saved_team():
    skill = _skill(team=[4])
    authoring = authoring_context(_user(), "web_chat")
    request = SimpleNamespace(
        extra_config={
            "skill_id": skill.id,
            "skill_session_id": "sess-1",
            "conversation_key": "skill:sess-1",
            AUTHORING_EXTRA_KEY: authoring,
        },
        user_message="保存成技能包",
        chat_history=[],
        thread_id="",
    )
    config = {"configurable": {"skill_session_id": "sess-1", "graph_request": request, "node_id": "skill_channel"}}
    prepared = prepare_conversation_skill_package(
        name="巡检",
        description="每天巡检时使用",
        triggers=["巡检"],
        skill_markdown=_BODY,
        graph_request=request,
        config=config,
    )
    publish_conversation_skill_package_choice(prepared, graph_request=request, config=config, messages=[], tool_call_id="call-1")
    draft = peek_pending_question("skill:sess-1")["skill_package_draft"]
    reply = try_commit_conversation_skill_package(
        {
            "skill_session_id": "sess-1",
            "group": 99,
            "choice_id": draft["choice_id"],
            "choice_option": "确认写入",
            AUTHORING_EXTRA_KEY: authoring,
        }
    )
    created = SkillPackage.objects.get()
    assert "巡检" in reply["reply"]
    assert created.team == [4]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("description", "  "),
        ("triggers", []),
        ("skill_markdown", ""),
    ],
)
def test_missing_field_does_not_issue_card(field, value):
    skill = _skill()
    prepared, _request = _issue(skill, **{field: value})
    assert prepared["ok"] is False
    assert "还缺" in prepared["text"]
    assert peek_pending_question("thread:thread-1") is None
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_no_permission_disabled_entry_and_empty_team_do_not_issue_card():
    skill = _skill()
    denied, _request = _issue(skill, authoring=authoring_context(_user(permission={"opspilot": set()}), "skill_test"))
    assert denied["ok"] is False
    assert "新增权限" in denied["text"]

    blocked, _request = _issue(skill, authoring=authoring_context(_user(), "embedded_chat"))
    assert blocked["ok"] is False
    assert "当前入口" in blocked["text"]

    ungrouped = _skill(name="empty-team", team=[])
    missing_team, _request = _issue(ungrouped, thread_id="thread-empty")
    assert missing_team["ok"] is False
    assert "管理分组" in missing_team["text"]
    assert peek_pending_question("thread:thread-1") is None
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_abandon_typed_text_expired_and_repeat_do_not_insert():
    skill = _skill()
    prepared, _request = _issue(skill)
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    abandoned = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="放弃"))
    assert abandoned.startswith("已放弃")
    assert SkillPackage.objects.count() == 0

    prepared, _request = _issue(skill, thread_id="thread-typed")
    draft = peek_pending_question("thread:thread-typed")["skill_package_draft"]
    typed = try_commit_conversation_skill_package(
        _confirm_params(skill, draft, thread_id="thread-typed", choice_id="", choice_option="", user_message="确认写入")
    )
    assert typed is None
    assert peek_pending_question("thread:thread-typed") is None
    assert SkillPackage.objects.count() == 0

    prepared, _request = _issue(skill, thread_id="thread-expire")
    draft = peek_pending_question("thread:thread-expire")["skill_package_draft"]
    cache_key = f"{PENDING_QUESTION_PREFIX}:thread:thread-expire"
    payload = cache.get(cache_key)
    payload["created_at"] = int(time.time() * 1000) - (PENDING_QUESTION_TTL_SECONDS + 5) * 1000
    cache.set(cache_key, payload, 3600)
    expired = try_commit_conversation_skill_package(_confirm_params(skill, draft, thread_id="thread-expire"))
    assert "失效" in expired
    assert SkillPackage.objects.count() == 0

    prepared, _request = _issue(skill, thread_id="thread-repeat")
    draft = peek_pending_question("thread:thread-repeat")["skill_package_draft"]
    params = _confirm_params(skill, draft, thread_id="thread-repeat", **{AUTHORING_EXTRA_KEY: authoring_context(_user(), "platform")})
    written = try_commit_conversation_skill_package(params)
    assert "已写入技能包" in written["reply"]
    attach = peek_pending_question("thread:thread-repeat")
    again = try_commit_conversation_skill_package(params)
    assert "失效" in again
    assert peek_pending_question("thread:thread-repeat")["skill_package_draft"]["choice_id"] == attach["skill_package_draft"]["choice_id"]
    assert SkillPackage.objects.count() == 1


@pytest.mark.django_db
def test_yes_attaches_the_new_package_and_no_leaves_it_unselected():
    skill = _skill()
    _prepared, _request = _issue(skill)
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    written = try_commit_conversation_skill_package(_confirm_params(skill, draft))
    created = SkillPackage.objects.get()
    skill.refresh_from_db()
    assert skill.skill_packages == ["keep-me"]
    assert written["choice"]["title"] == "要把这个技能包加到当前智能体吗？"
    assert peek_pending_question("thread:thread-1")["skill_package_draft"]["attach_package_id"] == created.id

    declined = try_commit_conversation_skill_package(
        _confirm_params(skill, peek_pending_question("thread:thread-1")["skill_package_draft"], choice_option="否")
    )
    skill.refresh_from_db()
    assert skill.skill_packages == ["keep-me"]
    assert declined["catalog"]["attached"] is False
    assert declined["catalog"]["package_id"] == created.package_id
    assert "添加技能包" in declined["reply"]
    assert "刷新" not in declined["reply"]
    assert SkillPackage.objects.count() == 1
    assert peek_pending_question("thread:thread-1") is None

    _prepared, _request = _issue(skill, thread_id="thread-yes")
    draft = peek_pending_question("thread:thread-yes")["skill_package_draft"]
    try_commit_conversation_skill_package(_confirm_params(skill, draft, thread_id="thread-yes"))
    accepted = try_commit_conversation_skill_package(
        _confirm_params(
            skill,
            peek_pending_question("thread:thread-yes")["skill_package_draft"],
            thread_id="thread-yes",
            choice_option="是",
        )
    )
    skill.refresh_from_db()
    added = SkillPackage.objects.exclude(id=created.id).get()
    assert accepted["catalog"]["attached"] is True
    assert "已把技能包" in accepted["reply"]
    assert skill.skill_packages[0] == "keep-me"
    assert skill.skill_packages[1]["id"] == added.id
    assert skill.skill_packages[1]["package_id"] == added.package_id
    assert skill.skill_packages[1]["name"] == added.name
    assert SkillPackage.objects.count() == 2
    assert peek_pending_question("thread:thread-yes") is None


@pytest.mark.django_db
def test_confirm_rechecks_permission_and_entry():
    skill = _skill()
    _prepared, _request = _issue(skill)
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    denied = try_commit_conversation_skill_package(
        _confirm_params(skill, draft, **{AUTHORING_EXTRA_KEY: authoring_context(_user(permission={"opspilot": set()}), "skill_test")})
    )
    assert "新增权限" in denied
    assert SkillPackage.objects.count() == 0

    _prepared, _request = _issue(skill)
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    blocked = try_commit_conversation_skill_package(_confirm_params(skill, draft, **{AUTHORING_EXTRA_KEY: authoring_context(_user(), "feishu")}))
    assert "当前入口" in blocked
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_create_failure_restores_pending_card(caplog, monkeypatch):
    skill = _skill()
    _prepared, _request = _issue(skill)
    pending = peek_pending_question("thread:thread-1")
    draft = pending["skill_package_draft"]
    created_at = pending["created_at"]
    params = _confirm_params(skill, draft)
    real_create = SkillPackage.objects.create
    boom = RuntimeError("db down")

    def _fail_once(*args, **kwargs):
        if _fail_once.calls == 0:
            _fail_once.calls += 1
            raise boom
        return real_create(*args, **kwargs)

    _fail_once.calls = 0
    monkeypatch.setattr(SkillPackage.objects, "create", _fail_once)
    caplog.set_level(logging.INFO, logger="opspilot")

    with pytest.raises(RuntimeError) as caught:
        try_commit_conversation_skill_package(params)

    restored = peek_pending_question("thread:thread-1")
    assert caught.value is boom
    assert SkillPackage.objects.count() == 0
    assert restored["created_at"] == created_at
    assert restored["kind"] == pending["kind"]
    assert restored["skill_package_draft"]["choice_id"] == draft["choice_id"]
    assert restored["skill_package_draft"]["name"] == draft["name"]
    assert restored["skill_package_draft"]["skill_markdown"] == draft["skill_markdown"]
    rendered = "\n".join(record.getMessage() for record in caplog.records if record.name == "opspilot")
    assert "SECRET_BODY_SENTINEL" not in rendered
    assert _BODY not in rendered

    reply = try_commit_conversation_skill_package(params)
    created = SkillPackage.objects.get()
    assert "已写入技能包" in reply["reply"]
    assert created.name == "查磁盘"
    assert created.skill_markdown == _BODY
    assert peek_pending_question("thread:thread-1")["skill_package_draft"]["attach_package_id"] == created.id


@pytest.mark.django_db
def test_middleware_ends_turn_only_when_draft_is_complete():
    skill = _skill()
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "生成技能包", authoring)

    def _state(**fields):
        args = {
            "name": "查磁盘",
            "description": "磁盘快满时使用",
            "triggers": ["磁盘"],
            "skill_markdown": "查看磁盘剩余空间。完成标准是看到剩余空间。SECRET_BODY_SENTINEL",
        }
        args.update(fields)
        return {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "call-pkg",
                            "name": PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
                            "args": args,
                        }
                    ],
                )
            ]
        }

    class _Runtime:
        def __init__(self, configurable):
            self.config = {"configurable": configurable}

    middleware = ConversationSkillPackageMiddleware()
    result = middleware.after_model(_state(), _Runtime(_config(request)["configurable"]))
    assert result["jump_to"] == "end"
    assert "SECRET_BODY_SENTINEL" not in result["messages"][1].content
    assert "要写入「查磁盘」" in result["messages"][1].content
    assert "SECRET_BODY_SENTINEL" not in result["messages"][0].content
    pending = peek_pending_question("thread:thread-1")
    assert pending["skill_package_draft"]["name"] == "查磁盘"
    assert result["messages"][1].response_metadata[TERMINAL_CHOICE_METADATA] == pending["choice_id"]
    assert "1." not in result["messages"][1].content
    assert messages_include_terminal_choice(result["messages"][-1:])

    assert middleware.before_model({"messages": [AIMessage(content="仓库里有多份内容，先选择一份。")]}, _Runtime(_config(request)["configurable"])) == {
        "jump_to": "end"
    }
    assert middleware.before_model(_state(), _Runtime(_config(request)["configurable"])) is None

    denied_request = _request(skill, "生成技能包", authoring_context(_user(permission={"opspilot": set()}), "skill_test"), thread_id="thread-denied")
    assert middleware.after_model(_state(), _Runtime(_config(denied_request)["configurable"])) is None


@pytest.mark.django_db
def test_direct_skill_package_tool_issues_receipt_only_for_a_complete_draft():
    from asgiref.sync import async_to_sync

    from apps.opspilot.metis.llm.tools.conversation_skill_package_tool import build_prepare_conversation_skill_package_tool

    tool = build_prepare_conversation_skill_package_tool()
    request = _request(_skill(), "生成技能包", authoring_context(_user(), "skill_test"))
    args = {"name": "查磁盘", "description": "磁盘快满时使用", "triggers": ["磁盘"], "skill_markdown": _BODY}
    call = {"id": "direct-draft", "type": "tool_call", "name": tool.name, "args": args}
    denied = async_to_sync(tool.ainvoke)({**call, "args": {**args, "name": ""}}, config=_config(request))
    assert not messages_include_terminal_choice([denied])
    assert peek_pending_question("thread:thread-1") is None

    issued = async_to_sync(tool.ainvoke)(call, config=_config(request))
    pending = peek_pending_question("thread:thread-1")
    assert issued.content == pending["question_text"]
    assert issued.artifact[TERMINAL_CHOICE_METADATA] == pending["choice_id"]
    assert messages_include_terminal_choice([issued])


def test_confirm_stream_does_not_load_model(monkeypatch):
    seen = {}

    def _commit(params):
        seen["params"] = params
        return "已写入技能包「查磁盘」。请刷新智能体配置页，在「添加技能包」里勾选。"

    def _prepare(_params):
        raise AssertionError("should not load model")

    monkeypatch.setattr(agui_chat, "try_commit_conversation_skill_package", _commit)
    monkeypatch.setattr(agui_chat, "_prepare_agui_chat_kwargs", _prepare)

    async def _collect():
        lines = []
        async for line in agui_chat._generate_agui_stream(
            {"thread_id": "thread-stream", "choice_id": "abc", "choice_option": "确认写入"},
            "skill",
            "basic",
            False,
            {"content": []},
            {},
            "127.0.0.1",
            "确认写入",
            1,
            None,
        ):
            lines.append(line)
        return lines

    lines = asyncio.run(_collect())
    text = "".join(lines)
    assert seen["params"]["choice_id"] == "abc"
    assert "TEXT_MESSAGE_CONTENT" in text
    assert "添加技能包" in text
    assert text.count("TEXT_MESSAGE_START") == 1
    assert text.index("RUN_STARTED") < text.index("TEXT_MESSAGE_CONTENT") < text.index("RUN_FINISHED")


def test_confirm_stream_emits_the_catalog_and_the_attach_choice(monkeypatch):
    def _commit(_params):
        return {
            "reply": "已写入技能包「查磁盘」。",
            "choice": {"choice_id": "abc", "title": "要把这个技能包加到当前智能体吗？"},
            "catalog": {"skill_id": 1, "package_id": "pkg-1", "attached": False},
        }

    def _prepare(_params):
        raise AssertionError("should not load model")

    monkeypatch.setattr(agui_chat, "try_commit_conversation_skill_package", _commit)
    monkeypatch.setattr(agui_chat, "_prepare_agui_chat_kwargs", _prepare)

    async def _collect():
        lines = []
        async for line in agui_chat._generate_agui_stream(
            {"thread_id": "thread-catalog", "choice_id": "abc", "choice_option": "确认写入"},
            "skill",
            "basic",
            False,
            {"content": []},
            {},
            "127.0.0.1",
            "确认写入",
            1,
            None,
        ):
            lines.append(line)
        return "".join(lines)

    text = asyncio.run(_collect())
    assert "skill_package_catalog_changed" in text
    assert "user_choice_request" in text
    assert "pkg-1" in text
    assert text.index("skill_package_catalog_changed") < text.index("TEXT_MESSAGE_CONTENT")
    assert text.index("TEXT_MESSAGE_CONTENT") < text.index("user_choice_request")
    assert text.index("RUN_STARTED") < text.index("RUN_FINISHED")


def test_tools_loader_discovers_conversation_skill_package():
    from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader

    tools = ToolsLoader.load_tools("langchain:conversation_skill_package")

    assert [tool.name for tool in tools] == [PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL]


def test_builtin_descriptor_is_opt_in_catalog_tool():
    from apps.core.utils.loader import LanguageLoader
    from apps.opspilot.metis.llm.tools import conversation_skill_package as package
    from apps.opspilot.services import builtin_tools

    class _EmptyLoader:
        def get(self, key):
            return ""

    zh = LanguageLoader(app="opspilot", default_lang="zh-Hans")
    en = LanguageLoader(app="opspilot", default_lang="en")
    descriptor = builtin_tools.build_builtin_conversation_skill_package_tool(zh)
    english = builtin_tools.build_builtin_conversation_skill_package_tool(en)
    fallback = builtin_tools.build_builtin_conversation_skill_package_tool(_EmptyLoader())
    runtime = builtin_tools.build_builtin_conversation_skill_package_runtime_tool({})
    builtin_ids = [value for name, value in vars(builtin_tools).items() if name.endswith("_TOOL_ID")]
    subtool = next(tool for tool in descriptor["tools"] if tool["name"] == PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL)

    assert descriptor["id"] == -13
    assert descriptor["is_build_in"] is True
    assert descriptor["name"] == "conversation_skill_package"
    assert descriptor["params"]["url"] == "langchain:conversation_skill_package"
    assert descriptor["params"]["kwargs"] == []
    assert descriptor["display_name"] == "生成技能包"
    assert descriptor["description"].strip() == "把对话内容或公开 GitHub 仓库做成可执行的技能包。"
    assert "确认" not in descriptor["description"]
    assert subtool["description"] == "把对话内容或公开 GitHub 仓库做成可执行的技能包。"
    assert english["display_name"] == "Generate Skill Package"
    assert english["description"].strip() == "Turn the conversation or a public GitHub repository into an executable skill package."
    assert "confirm" not in english["description"].lower()
    assert fallback["description"] == (package.__doc__ or "").strip()
    assert runtime["url"] == "langchain:conversation_skill_package"
    assert builtin_ids.count(-13) == 1


def test_collect_skips_skill_package_tool_when_authoring_has_no_selected_tools():
    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    node = ToolsNodes()
    node.all_tools = []
    node.tools = []
    request = SimpleNamespace(
        extra_config={
            AUTHORING_EXTRA_KEY: authoring_context(_user(), "skill_test"),
        }
    )

    tools = node._collect_deepagent_tools(request)

    assert PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL not in {getattr(tool, "name", "") for tool in tools}


def test_selected_tools_include_conversation_skill_package():
    from apps.opspilot.services.builtin_tools import selected_tools_include_conversation_skill_package

    assert selected_tools_include_conversation_skill_package([{"id": -13}]) is True
    assert selected_tools_include_conversation_skill_package([{"rawName": "conversation_skill_package", "name": "生成技能包"}]) is True
    assert selected_tools_include_conversation_skill_package([{"name": "conversation_skill_package"}]) is True
    assert selected_tools_include_conversation_skill_package([]) is False


def test_authoring_prompt_follows_selected_catalog_tool():
    from apps.opspilot.enum import SkillTypeChoices
    from apps.opspilot.services.chat_service import ChatService

    model = SimpleNamespace(
        openai_api_base="http://llm.example/v1",
        openai_api_key="key",
        model_name="gpt-4",
        protocol_type="openai",
        vendor_id=None,
        pk=1,
        context_window_tokens=8000,
    )

    def _params(tools):
        return {
            "user_message": "请做成技能包",
            "chat_history": [],
            "conversation_window_size": 10,
            "skill_prompt": "system",
            "skill_params": [],
            "user_id": 1,
            "skill_type": SkillTypeChoices.KNOWLEDGE_TOOL,
            AUTHORING_EXTRA_KEY: authoring_context(_user(), "skill_test"),
            "tools": tools,
        }

    selected, _, _ = ChatService.format_chat_server_kwargs(_params([{"id": -13}]), model)
    absent, _, _ = ChatService.format_chat_server_kwargs(_params([]), model)

    assert AUTHORING_PROMPT_SUFFIX in selected["system_message_prompt"]
    assert AUTHORING_PROMPT_SUFFIX not in absent["system_message_prompt"]
