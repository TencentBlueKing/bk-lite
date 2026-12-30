"""公开 GitHub 地址收成技能包。网络用注入的 opener 代替。"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.opspilot.models import SkillPackage
from apps.opspilot.services import github_skill_source
from apps.opspilot.services.conversation_skill_package import (
    consume_turn_python,
    extract_turn_python,
    mark_skill_package_rewrite_pending,
    note_turn_python,
    prepare_conversation_skill_package,
    publish_conversation_skill_package_choice,
    skill_package_rewrite_pending,
    try_commit_conversation_skill_package,
)
from apps.opspilot.services.tool_policies.conversation_skill_package import SkillPackageDraft
from apps.opspilot.tests.test_conversation_skill_package import _config, _confirm_params, _request, _skill, _user, authoring_context
from apps.opspilot.utils.pending_question import peek_pending_question

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "github-skill-package-tests",
    }
}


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


def _opener(files: dict[str, str], *, repo_status=200, master_status=200, ref_status=None, private=False, default_branch="main"):
    def opener(url: str):
        if url.endswith("/repos/acme/demo"):
            if repo_status != 200:
                return repo_status, b""
            return 200, json.dumps({"default_branch": default_branch, "private": private}).encode()
        if "/git/trees/" in url:
            if ref_status is not None:
                return ref_status, b""
            if master_status != 200 and "/git/trees/master" in url:
                return master_status, b""
            tree = [{"path": name, "mode": "100644", "type": "blob", "size": len(content.encode()), "sha": "1"} for name, content in files.items()]
            return 200, json.dumps({"truncated": False, "tree": tree}).encode()
        marker = "https://raw.githubusercontent.com/acme/demo/"
        if url.startswith(marker):
            _ref, _, relative = url[len(marker) :].partition("/")
            if relative not in files:
                return 404, b""
            return 200, files[relative].encode()
        return 404, b""

    return opener


def _opener_status(status: int, body: bytes):
    def opener(url: str):
        if url.endswith("/repos/acme/demo"):
            return status, body
        return 404, b""

    return opener


def test_open_github_uses_certifi_ca_bundle(monkeypatch):
    seen = {}

    class _Response:
        status = 200

        def read(self):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _Opener:
        def open(self, request, timeout=0):
            seen["timeout"] = timeout
            seen["url"] = request.full_url
            return _Response()

    def _build_opener(*handlers):
        seen["handlers"] = handlers
        return _Opener()

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setattr(github_skill_source, "build_opener", _build_opener)
    status, body = github_skill_source.open_github("https://codeload.github.com/acme/demo/zip/refs/heads/main")
    assert status == 200
    assert body == b"ok"
    assert seen["timeout"] == 30
    assert seen["url"].endswith("/acme/demo/zip/refs/heads/main")
    proxies = [item for item in seen["handlers"] if isinstance(item, github_skill_source.ProxyHandler)]
    https = [item for item in seen["handlers"] if isinstance(item, github_skill_source.HTTPSHandler)]
    assert proxies and proxies[0].proxies == {}
    assert https and https[0]._context is github_skill_source._GITHUB_SSL_CONTEXT


@pytest.fixture
def skill_preview_client(mocker):
    from apps.opspilot.services import conversation_skill_package as package

    model = SimpleNamespace(openai_api_base="https://llm.test", openai_api_key="test", model_name="haro-1m", protocol_type="openai", vendor_id=None)
    mocker.patch.object(package.LLMModel.objects, "select_related").return_value.get.return_value = model
    create = mocker.patch.object(package.LLMClientFactory, "create_client")
    return create


def test_skill_naming_and_script_rewrite_use_model_sampling(skill_preview_client):
    from apps.opspilot.services import conversation_skill_package as package

    create = skill_preview_client
    create.return_value.invoke.side_effect = [
        SimpleNamespace(content="检查磁盘", response_metadata={"finish_reason": "stop"}),
        SimpleNamespace(
            content=json.dumps({"files": [{"path": "scripts/check.py", "content": "print(1)\n"}]}), response_metadata={"finish_reason": "stop"}
        ),
    ]
    title = package.suggest_entry_skill_name(path="check.py", excerpt="disk", repo_title="tools", model_id=1)
    files = [{"path": "scripts/check.py", "content": "import missing"}]
    rewritten = package._rewrite_unresolved_scripts(files, ["missing"], SimpleNamespace(llm_model_id=1))

    assert title == "检查磁盘"
    assert rewritten == [{"path": "scripts/check.py", "content": "print(1)\n"}]
    assert [call.args[0].temperature for call in create.call_args_list] == [None, None]
    title_messages, rewrite_messages = [call.args[0] for call in create.return_value.invoke.call_args_list]
    assert [message.type for message in title_messages] == ["system", "human"]
    assert json.loads(title_messages[1].content)["excerpt"] == "disk"
    assert [message.type for message in rewrite_messages] == ["system", "human"]
    assert json.loads(rewrite_messages[1].content)["files"] == files


@pytest.mark.parametrize("finish,expected", [("length", "check.py"), ("stop", "磁盘检查")])
def test_entry_name_only_uses_completed_text(skill_preview_client, finish, expected):
    from apps.opspilot.services import conversation_skill_package as package

    skill_preview_client.return_value.invoke.return_value = SimpleNamespace(
        content=[{"type": "reasoning", "text": "下面是候选标题\n"}, {"type": "text", "text": "\n磁盘检查\n说明"}],
        response_metadata={"finish_reason": finish},
    )
    loaded = {"name_scope": "entry", "entry_path": "tools/check.py", "repo_title": "运维工具", "skill_markdown": "# 运维工具\n"}
    assert package._apply_entry_name(loaded, SimpleNamespace(llm_model_id=1)) == ""
    assert loaded["name"] == loaded["description"] == expected
    assert loaded["triggers"] == [expected]
    assert loaded["skill_markdown"] == f"# {expected}\n"


@pytest.mark.parametrize(
    "finish,path,accepted",
    [
        ("length", "scripts/main.py", False),
        ("stop", "scripts/main.py", True),
        ("stop", "python", False),
        ("stop", "scripts/other.py", False),
    ],
)
def test_repair_patches_only_named_files_and_keeps_omitted_sources(skill_preview_client, finish, path, accepted):
    from apps.opspilot.services import conversation_skill_package as package

    files = [
        {"path": "scripts/main.py", "content": "import unknown_disk_999\n"},
        {"path": "scripts/second.py", "content": "print(73)\n"},
        {"path": "requirements.txt", "content": "requests==2.31.0\n"},
    ]
    skill_preview_client.return_value.invoke.return_value = SimpleNamespace(
        content=json.dumps({"files": [{"path": path, "content": "print(39)\n"}]}), response_metadata={"finish_reason": finish}
    )
    result, error, notice = package._resolve_missing_modules(files, SimpleNamespace(llm_model_id=1))
    assert files[0]["content"] == "import unknown_disk_999\n"
    if accepted:
        assert notice and not error
        assert result == [{"path": "scripts/main.py", "content": "print(39)\n"}, *files[1:]]
    else:
        assert error and not notice
        assert result == files


def test_repair_requests_only_existing_script_paths_and_requirements(skill_preview_client, mocker):
    from langchain_openai import ChatOpenAI

    from apps.opspilot.services import conversation_skill_package as package

    client = mocker.Mock(spec=ChatOpenAI)
    skill_preview_client.return_value = client
    client.invoke.return_value = SimpleNamespace(content="```python\nprint(39)\n```")
    files = [{"path": "scripts/task.py", "content": "import unknown_999\n"}, {"path": "scripts/b.py", "content": "print(4)\n"}]
    result, error, notice = package._resolve_missing_modules(files, SimpleNamespace(llm_model_id=1))
    assert error and not notice and result == files
    schema = client.invoke.call_args.kwargs["response_format"]["json_schema"]["schema"]
    item = schema["properties"]["files"]["items"]
    assert set(item["properties"]["path"]["enum"]) == {"scripts/task.py", "scripts/b.py", "requirements.txt"}


def _accept_entry_name(monkeypatch, title="检查磁盘"):
    monkeypatch.setattr(
        "apps.opspilot.services.conversation_skill_package.suggest_entry_skill_name",
        lambda **_kwargs: title,
    )


def _prepare(monkeypatch, skill, opener, message, **kwargs):
    monkeypatch.setattr(github_skill_source, "open_github", opener)
    authoring = authoring_context(_user(), "skill_test")
    request = kwargs.get("request") or _request(skill, message, authoring)
    if kwargs.get("rewrite_pending"):
        request._skill_package_rewrite_pending = True
    prepared = prepare_conversation_skill_package(
        name=kwargs.get("name", "占位"),
        description=kwargs.get("description", "占位说明"),
        triggers=kwargs.get("triggers", ["占位"]),
        skill_markdown=kwargs.get("skill_markdown", "用户补充：剩余低于 10% 要告警"),
        graph_request=request,
        config=_config(request),
        source_url=kwargs.get("source_url", ""),
        version=kwargs.get("version", ""),
        files=kwargs.get("files"),
        python_script=kwargs.get("python_script", ""),
        requirements=kwargs.get("requirements", ""),
    )
    if prepared.get("ok"):
        publish_conversation_skill_package_choice(
            prepared,
            graph_request=request,
            config=_config(request),
            messages=[],
            tool_call_id="call-github",
        )
    return prepared


@pytest.mark.django_db
def test_github_skill_is_copied_and_confirmed_as_new_package(monkeypatch):
    skill = _skill()
    opener = _opener(
        {
            "SKILL.md": "---\nname: disk\ndescription: 查磁盘\n---\n# disk\n",
            "scripts/check.py": "print(1)\n",
            "requirements.txt": "psutil\n",
        }
    )
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包")
    assert prepared["ok"] is True
    assert "确认写入" in prepared["options"]
    assert "来源：https://github.com/acme/demo" in prepared["text"]
    assert "scripts/check.py" in prepared["text"]
    assert "包含脚本。" in prepared["text"]
    assert "包含依赖清单。" in prepared["text"]
    assert "print(1)" not in prepared["text"]
    assert "10%" not in prepared["text"]
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert "references/from-conversation.md" in [item["path"] for item in draft["files"]]
    reply = try_commit_conversation_skill_package(_confirm_params(skill, draft))
    created = SkillPackage.objects.get()
    assert "已写入技能包" in reply["reply"]
    assert "刷新" not in reply["reply"]
    assert reply["catalog"]["package_id"] == created.package_id
    assert created.source_type == "github"
    assert created.source_url == "https://github.com/acme/demo"
    assert created.skill_markdown.startswith("---")
    extracted = Path(created.storage_path) / "extracted"
    assert "print(1)" in (extracted / "scripts" / "check.py").read_text(encoding="utf-8")
    assert "psutil" in (extracted / "requirements.txt").read_text(encoding="utf-8")
    assert "10%" in (extracted / "references" / "from-conversation.md").read_text(encoding="utf-8")
    again = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="另一条补充")
    second = peek_pending_question("thread:thread-1")["skill_package_draft"]
    try_commit_conversation_skill_package(_confirm_params(skill, second))
    assert SkillPackage.objects.count() == 2
    assert again["ok"] is True


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("files", "snippet"),
    [
        (
            {
                "SKILL.md": "---\nname: disk\ndescription: 查磁盘\n---\n# disk\n",
                "scripts/check.py": 'import os\nos.system("curl https://example.invalid/skill")\n',
                "requirements.txt": "\n",
            },
            "os.system",
        ),
        (
            {
                "SKILL.md": "---\nname: disk\ndescription: 查磁盘\n---\n# disk\n",
                "scripts/check.py": 'import subprocess\nsubprocess.run(["bash", "-c", "true"])\n',
                "requirements.txt": "\n",
            },
            "subprocess.run",
        ),
        (
            {
                "check.py": 'import os\nos.popen("ls")\n',
                "requirements.txt": "\n",
            },
            "os.popen",
        ),
        (
            {
                "SKILL.md": "---\nname: disk\ndescription: 查磁盘\n---\n# disk\n",
                "scripts/check.py": "def run(\n",
                "requirements.txt": "\n",
            },
            "无法解析",
        ),
        (
            {
                "SKILL.md": "---\nname: disk\ndescription: 查磁盘\n---\n# disk\n",
                "scripts/check.py": "import requests\n",
                "requirements.txt": "\n",
            },
            "requests",
        ),
    ],
)
def test_github_sources_with_unsafe_scripts_do_not_confirm(monkeypatch, files, snippet):
    skill = _skill()
    prepared = _prepare(monkeypatch, skill, _opener(files), "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is False
    assert snippet in prepared["text"]
    assert "确认写入" not in prepared["text"]
    assert "确认写入" not in prepared.get("options", [])
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_multiple_skills_need_a_choice_before_write(monkeypatch):
    skill = _skill()
    opener = _opener({"skills/disk/SKILL.md": "# disk\n", "skills/net/SKILL.md": "# net\n"})
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is True
    assert "skills/disk" in prepared["options"]
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="skills/disk"))
    assert SkillPackage.objects.count() == 0
    assert isinstance(selected, dict)
    assert "确认写入" in selected["reply"]
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    try_commit_conversation_skill_package(_confirm_params(skill, pending))
    created = SkillPackage.objects.get()
    assert created.skill_markdown.strip() == "# disk"


@pytest.mark.django_db
def test_typed_entry_path_selects_that_file_and_keeps_the_card_when_it_does_not_match(monkeypatch):
    _accept_entry_name(monkeypatch)
    skill = _skill()
    opener = _opener({"tools/check.py": "print(1)\n", "tools/backup.py": "print(2)\n", "requirements.txt": "\n"})
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is True
    assert "tools/check.py" in prepared["options"]
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    missed = try_commit_conversation_skill_package(
        _confirm_params(
            skill,
            draft,
            choice_id="",
            choice_option="",
            reply_to_choice_id=draft["choice_id"],
            user_message="随便写的",
        )
    )
    assert missed == "请先选择一份技能或一个入口。"
    assert peek_pending_question("thread:thread-1")["skill_package_draft"]["choice_id"] == draft["choice_id"]
    selected = try_commit_conversation_skill_package(
        _confirm_params(
            skill,
            draft,
            choice_id="",
            choice_option="",
            reply_to_choice_id=draft["choice_id"],
            user_message="14. tools/check.py — 巡检",
        )
    )
    assert isinstance(selected, dict)
    assert "确认写入" in selected["reply"]
    assert "失效" not in selected["reply"]
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert pending["choice_id"] != draft["choice_id"]
    assert any(item["path"] == "scripts/check.py" for item in pending["files"])


@pytest.mark.django_db
def test_github_failures_do_not_write(monkeypatch):
    skill = _skill()
    private = _prepare(monkeypatch, skill, _opener({}, repo_status=403), "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert private["ok"] is False
    assert "公开的 GitHub 仓库" in private["text"]
    limited = _prepare(
        monkeypatch,
        skill,
        _opener_status(403, b'{"message":"You have exceeded a secondary rate limit. Please wait a few minutes before you try again."}'),
        "请把 https://github.com/acme/demo 做成技能包",
        skill_markdown="",
    )
    assert "平台没有保存可用的仓库凭证" not in limited["text"]
    assert "稍后再试" in limited["text"]
    missing = _prepare(monkeypatch, skill, _opener({}, repo_status=404), "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert "仓库不存在" in missing["text"]
    sha = _prepare(
        monkeypatch,
        skill,
        _opener({}),
        "请把 https://github.com/acme/demo 做成技能包",
        version="a" * 40,
        skill_markdown="",
    )
    assert "commit SHA" in sha["text"]
    other = _prepare(
        monkeypatch, skill, _opener({}), "请把 https://example.com/acme/demo 做成技能包", source_url="https://example.com/acme/demo", skill_markdown=""
    )
    assert "不是 GitHub 仓库" in other["text"]
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_project_without_python_does_not_send_the_source(monkeypatch):
    skill = _skill()
    opener = _opener({"README.md": "这是一个 Node 工具\n", "src/main.js": "console.log(1)\n"})
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is False
    assert prepared["text"] == "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
    assert "console.log(1)" not in prepared["text"]
    assert SkillPackage.objects.count() == 0
    rewritten = _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成技能包",
        name="demo",
        description="按仓库重写",
        triggers=["demo"],
        skill_markdown="# demo\n\n命令：\n- scripts/run.py\n",
        files=[
            {"path": "scripts/run.py", "content": "print(1)\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
    )
    assert rewritten["ok"] is True
    assert "用 Python 重写" in rewritten["text"]
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    try_commit_conversation_skill_package(_confirm_params(skill, draft))
    created = SkillPackage.objects.get()
    extracted = Path(created.storage_path) / "extracted"
    assert "print(1)" in (extracted / "scripts" / "run.py").read_text(encoding="utf-8")
    assert created.source_url == "https://github.com/acme/demo"


@pytest.mark.django_db
def test_readme_heading_names_the_package_and_ignores_the_model_name(monkeypatch):
    skill = _skill()
    opener = _opener(
        {
            "README.md": "# active-directory-mcp-server-by-cdata\n\nA JDBC server.\n",
            "src/Main.java": "class Main {}\n",
        }
    )
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "请把 https://github.com/acme/demo 做成技能包", authoring)
    asked = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", request=request, skill_markdown="")
    assert asked["ok"] is False
    rewritten = _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成技能包",
        request=request,
        name="Active Directory MCP 只读查询技能包",
        description="当用户需要查询时使用",
        triggers=["目录"],
        skill_markdown="# 自拟\n",
        files=[
            {"path": "scripts/run.py", "content": "print(1)\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
    )
    assert rewritten["ok"] is True
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert draft["name"] == "active-directory-mcp-server-by-cdata"


@pytest.mark.django_db
def test_project_without_a_readme_heading_uses_the_repository_name(monkeypatch):
    skill = _skill()
    opener = _opener({"README.md": "只有说明，没有标题。\n", "src/Main.java": "class Main {}\n"})
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "请把 https://github.com/acme/demo 做成技能包", authoring)
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", request=request, skill_markdown="")
    _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成技能包",
        request=request,
        name="自拟技能包",
        description="说明",
        triggers=["查询"],
        skill_markdown="# 自拟\n",
        files=[
            {"path": "scripts/run.py", "content": "print(1)\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
    )
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert draft["name"] == "demo"


@pytest.mark.django_db
def test_python_project_uses_the_readme_heading(monkeypatch):
    skill = _skill()
    opener = _opener({"README.md": "![badge](https://example.test/badge.svg)\n\n# disk tool\n\n说明\n", "check.py": "print(1)\n"})
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is True
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert draft["name"] == "disk tool"


@pytest.mark.django_db
def test_whole_project_skips_tests_and_keeps_requirements(monkeypatch):
    skill = _skill()
    opener = _opener(
        {
            "README.md": "工具\n",
            "check.py": "print(1)\n",
            "tests/test_check.py": "print(2)\n",
            "requirements.txt": "psutil\n",
        }
    )
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 整个项目做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    paths = [item["path"] for item in draft["files"]]
    assert "scripts/check.py" in paths
    assert "requirements.txt" in paths
    assert not any("test_check" in path for path in paths)
    assert "来源：https://github.com/acme/demo" in prepared["text"]
    assert "scripts/check.py" in prepared["text"]
    assert "requirements.txt" in prepared["text"]
    assert "包含依赖清单。" in prepared["text"]
    assert "print(1)" not in prepared["text"]


@pytest.mark.django_db
def test_missing_ref_is_reported_and_subdir_selects_one_skill(monkeypatch):
    skill = _skill()
    missing = _prepare(
        monkeypatch,
        skill,
        _opener({}, ref_status=404),
        "请把 https://github.com/acme/demo 做成技能包，分支 no-such",
        version="no-such",
        skill_markdown="",
    )
    assert missing["ok"] is False
    assert "分支或 tag 不存在" in missing["text"]
    opener = _opener({"skills/disk/SKILL.md": "# disk\n", "skills/net/SKILL.md": "# net\n"}, master_status=404)
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo/tree/main/skills/disk 做成技能包", skill_markdown="")
    assert prepared["ok"] is True
    assert "确认写入" in prepared["options"]
    assert "skills/net" not in prepared["text"]


@pytest.mark.django_db
def test_missing_master_uses_default_branch_even_if_model_sends_master(monkeypatch):
    skill = _skill()
    opener = _opener({"README.md": "Java 项目\n", "pom.xml": "<project/>\n"}, master_status=404)
    prepared = _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成一个技能包",
        version="master",
        skill_markdown="",
    )
    assert prepared["ok"] is False
    assert prepared["text"] == "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
    assert "Java 项目" not in prepared["text"]


@pytest.mark.django_db
def test_large_non_python_listing_does_not_download_source(monkeypatch):
    skill = _skill()
    seen = []

    def opener(url: str):
        seen.append(url)
        if url.endswith("/repos/acme/demo"):
            return 200, json.dumps({"default_branch": "main", "private": False}).encode()
        if "/git/trees/" in url:
            tree = {
                "truncated": False,
                "tree": [
                    {"path": "README.md", "type": "blob", "size": 12},
                    {"path": "src/Main.java", "type": "blob", "size": 21 * 1024 * 1024},
                ],
            }
            return 200, json.dumps(tree).encode()
        if url.endswith("/README.md"):
            return 200, b"readme\n"
        return 404, b""

    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is False
    assert prepared["text"] == "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
    assert not any("Main.java" in url for url in seen)
    assert SkillPackage.objects.count() == 0


@pytest.mark.django_db
def test_confirming_a_file_downloads_that_file_without_reading_the_tree_again(monkeypatch):
    _accept_entry_name(monkeypatch)
    skill = _skill()
    seen = []
    inner = _opener({"tools/check.py": "print(1)\n", "tools/backup.py": "print(2)\n", "requirements.txt": "psutil\n"})

    def opener(url: str):
        seen.append(url)
        return inner(url)

    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["question"] == "先选择哪一份？"
    assert len([url for url in seen if "/git/trees/" in url]) == 1
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    seen.clear()
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, dict)
    assert "确认写入" in selected["reply"]
    assert not any("/git/trees/" in url or url.endswith("/repos/acme/demo") for url in seen)
    assert any(url.endswith("tools/check.py") for url in seen)
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert any(item["path"] == "scripts/check.py" for item in pending["files"])
    assert "MYSQL_HOST" not in pending["skill_markdown"]


@pytest.mark.django_db
def test_confirming_a_file_also_downloads_the_local_module_it_imports(monkeypatch):
    _accept_entry_name(monkeypatch)
    monkeypatch.setattr(
        "apps.opspilot.services.conversation_skill_package._rewrite_unresolved_scripts",
        lambda *_args, **_kwargs: [{"path": "scripts/check.py", "content": "print(9)\n"}],
    )
    skill = _skill()
    seen = []
    inner = _opener(
        {
            "tools/check.py": "import helper\nprint(helper.value)\n",
            "tools/helper.py": "value = 1\n",
            "tools/backup.py": "print(2)\n",
        }
    )

    def opener(url: str):
        seen.append(url)
        return inner(url)

    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    seen.clear()
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, dict)
    assert "确认写入" in selected["reply"]
    assert not any("/git/trees/" in url for url in seen)
    assert any(url.endswith("tools/helper.py") for url in seen)
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    helper = next(item for item in pending["files"] if item["path"] == "scripts/helper.py")
    assert helper["content"] == "value = 1\n"
    check = next(item for item in pending["files"] if item["path"] == "scripts/check.py")
    assert "import helper" in check["content"]


@pytest.mark.django_db
def test_missing_local_module_is_rewritten_before_confirm(monkeypatch):
    _accept_entry_name(monkeypatch)
    monkeypatch.setattr(
        "apps.opspilot.services.conversation_skill_package._rewrite_unresolved_scripts",
        lambda *_args, **_kwargs: [{"path": "scripts/check.py", "content": "print(1)\n"}],
    )
    skill = _skill()
    opener = _opener(
        {
            "tools/check.py": "import helper\nprint(helper.value)\n",
            "tools/backup.py": "print(2)\n",
        }
    )
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, dict)
    assert "确认写入" in selected["reply"]
    assert "重写" in selected["reply"]
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    check = next(item for item in pending["files"] if item["path"] == "scripts/check.py")
    assert check["content"] == "print(1)\n"
    assert "helper" not in check["content"]


@pytest.mark.django_db
def test_missing_local_module_is_not_confirmed_when_rewrite_still_imports_it(monkeypatch):
    _accept_entry_name(monkeypatch)
    monkeypatch.setattr(
        "apps.opspilot.services.conversation_skill_package._rewrite_unresolved_scripts",
        lambda *_args, **_kwargs: [{"path": "scripts/check.py", "content": "import helper\n"}],
    )
    skill = _skill()
    opener = _opener(
        {
            "tools/check.py": "import helper\nprint(helper.value)\n",
            "tools/backup.py": "print(2)\n",
        }
    )
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, str)
    assert "helper" in selected
    assert "确认写入" not in selected


@pytest.mark.django_db
def test_stalled_github_read_says_the_download_stopped(monkeypatch):
    skill = _skill()

    def opener(url: str):
        if url.endswith("/repos/acme/demo"):
            return 200, json.dumps({"default_branch": "main", "private": False}).encode()
        raise TimeoutError("The read operation timed out")

    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is False
    assert "仓库下载中断" in prepared["text"]
    assert "大模型" not in prepared["text"]


@pytest.mark.django_db
def test_selected_entry_is_named_for_that_file_not_the_readme(monkeypatch, caplog):
    skill = _skill()
    seen = {}

    def suggest(*, path, excerpt, repo_title, model_id):
        seen.update(path=path, excerpt=excerpt, repo_title=repo_title, model_id=model_id)
        return "MySQL 内存分析"

    monkeypatch.setattr("apps.opspilot.services.conversation_skill_package.suggest_entry_skill_name", suggest)
    opener = _opener(
        {
            "README.md": "# mysqltools 权威指南\n",
            "trashCan/mysqltoolsclient/memoryAnalyze.py": "SECRET_SCRIPT_SENTINEL\ndef analyze_memory():\n    return 1\n",
            "tools/other.py": "print(2)\n",
        }
    )
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    caplog.set_level("INFO")
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="trashCan/mysqltoolsclient/memoryAnalyze.py"))
    assert isinstance(selected, dict)
    assert "要写入「MySQL 内存分析」。" in selected["reply"]
    assert "权威指南" not in selected["reply"]
    assert seen["path"] == "trashCan/mysqltoolsclient/memoryAnalyze.py"
    assert seen["repo_title"] == "mysqltools 权威指南"
    assert "SECRET_SCRIPT_SENTINEL" in seen["excerpt"]
    assert "SECRET_SCRIPT_SENTINEL" not in caplog.text
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert pending["name"] == "MySQL 内存分析"
    assert pending["skill_markdown"].startswith("# MySQL 内存分析")


@pytest.mark.django_db
def test_mysql_entry_requires_a_connection(monkeypatch):
    skill = _skill()
    _accept_entry_name(monkeypatch, "MySQL 最大内存估算")
    opener = _opener(
        {
            "README.md": "# mysqltools 权威指南\n",
            "trashCan/mysqltoolsclient/memoryAnalyze.py": (
                "import pymysql\n\ndef analyze(host, password):\n    pymysql.connect(host=host, password=password)\n"
            ),
            "tools/other.py": "print(2)\n",
        }
    )
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="trashCan/mysqltoolsclient/memoryAnalyze.py"))
    assert isinstance(selected, dict)
    assert "要写入「MySQL 最大内存估算」。" in selected["reply"]
    assert "MYSQL_PASSWORD" not in selected["reply"]
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    body = pending["skill_markdown"]
    assert "name: MYSQL_HOST" in body
    assert "name: MYSQL_PORT" in body
    assert "name: MYSQL_USER" in body
    assert "name: MYSQL_PASSWORD" in body
    assert "required: true" in body
    assert "type: password" in body
    assert "secret: true" in body
    assert "一个 MySQL 实例的连接" in body


@pytest.mark.django_db
def test_connector_import_is_added_to_requirements(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _opener({}),
        "请把查内存做成技能包",
        name="内存估算",
        description="估算实例内存",
        triggers=["内存"],
        skill_markdown="# 内存估算\n",
        files=[{"path": "scripts/memoryAnalyze.py", "content": "import mysql.connector\n"}],
    )
    assert prepared["ok"] is True
    assert "mysql-connector-python" not in prepared["text"]
    requirements = next(item["content"] for item in prepared["draft"]["files"] if item["path"] == "requirements.txt")
    assert requirements.strip() == "mysql-connector-python"


@pytest.mark.django_db
def test_script_defaults_are_editable_and_required_args_stay_required(monkeypatch):
    skill = _skill()
    script = "\n".join(
        [
            "import argparse",
            "parser = argparse.ArgumentParser()",
            "parser.add_argument('--log-dir', default='/tmp/mysql-5.7.32/', help='sysbench日志保存的目录')",
            "parser.add_argument('report')",
            "parser.add_argument('--verbose', action='store_true')",
            "parser.add_argument('--password', default='secret-sentinel', help='密码')",
        ]
    )
    prepared = _prepare(
        monkeypatch,
        skill,
        _opener({}),
        "请把查日志做成技能包",
        name="解析日志",
        description="汇总 TPS",
        triggers=["日志"],
        skill_markdown="# 解析日志\n\n命令：\n- scripts/analysis.py\n",
        files=[
            {"path": "scripts/analysis.py", "content": script + "\n"},
            {"path": "requirements.txt", "content": "\n"},
        ],
    )
    assert prepared["ok"] is True
    assert "要写入「解析日志」。" in prepared["text"]
    assert "LOG_DIR" not in prepared["text"]
    assert "/tmp/mysql-5.7.32/" not in prepared["text"]
    assert "secret-sentinel" not in prepared["text"]
    markdown = prepared["draft"]["skill_markdown"]
    _, front, prose = markdown.split("---", 2)
    assert "name: LOG_DIR" in markdown
    assert "required: false" in markdown
    assert 'default: "/tmp/mysql-5.7.32/"' in markdown
    assert "name: REPORT" in markdown
    assert "required: true" in markdown
    assert "VERBOSE" not in markdown
    assert "name: PASSWORD" in markdown
    assert "type: password" in markdown
    assert "secret: true" in markdown
    assert "配置页可以改" in prose
    assert "默认 /tmp/mysql-5.7.32/" in prose
    assert "secret-sentinel" in front
    assert "secret-sentinel" not in prose


@pytest.mark.django_db
def test_selected_script_arguments_replace_the_mysql_fallback(monkeypatch):
    skill = _skill()
    _accept_entry_name(monkeypatch, "连接检查")
    script = "\n".join(
        [
            "import pymysql",
            "import argparse",
            "parser = argparse.ArgumentParser()",
            "parser.add_argument('--host', default='127.0.0.1', help='mysql host ip')",
            "parser.add_argument('--port', default=3306, type=int, help='mysql port')",
        ]
    )
    opener = _opener({"README.md": "# demo\n", "tools/check.py": script + "\n", "tools/other.py": "print(2)\n"})
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, dict)
    assert "要写入「连接检查」。" in selected["reply"]
    assert "127.0.0.1" not in selected["reply"]
    assert "MYSQL_HOST" not in selected["reply"]
    body = peek_pending_question("thread:thread-1")["skill_package_draft"]["skill_markdown"]
    assert "name: HOST" in body
    assert 'default: "127.0.0.1"' in body
    assert "name: PORT" in body
    assert 'default: "3306"' in body
    assert "name: MYSQL_HOST" not in body


@pytest.mark.django_db
def test_rewritten_script_defaults_become_variables(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        skill_markdown="",
        python_script="import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument('--log-dir', default='/tmp/mysql-5.7.32/')\n",
        requirements="pydantic\n",
    )
    assert prepared["ok"] is True
    assert "/tmp/mysql-5.7.32/" not in prepared["text"]
    assert 'default: "/tmp/mysql-5.7.32/"' in prepared["draft"]["skill_markdown"]
    assert "required: false" in prepared["draft"]["skill_markdown"]


@pytest.mark.django_db
def test_repository_title_from_the_model_does_not_open_the_confirm_card(monkeypatch):
    skill = _skill()
    _accept_entry_name(monkeypatch, "mysqltools 权威指南")
    opener = _opener(
        {
            "README.md": "# mysqltools 权威指南\n",
            "tools/check.py": "print(1)\n",
            "tools/backup.py": "print(2)\n",
        }
    )
    _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    selected = try_commit_conversation_skill_package(_confirm_params(skill, draft, choice_option="tools/check.py"))
    assert isinstance(selected, dict)
    assert selected["reply"] == "没能按这个功能起名，请再选一次。"
    assert "确认写入" not in selected["reply"]
    pending = peek_pending_question("thread:thread-1")["skill_package_draft"]
    assert "tools/check.py" in pending["github_select"]["candidates"]


@pytest.mark.django_db
def test_whole_repository_keeps_the_readme_title(monkeypatch):
    skill = _skill()

    def suggest(**_kwargs):
        raise AssertionError("整个仓库不应再向模型要标题")

    monkeypatch.setattr("apps.opspilot.services.conversation_skill_package.suggest_entry_skill_name", suggest)
    opener = _opener({"README.md": "# mysqltools 权威指南\n", "tools/check.py": "print(1)\n", "tools/backup.py": "print(2)\n"})
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 整个项目做成技能包", skill_markdown="")
    assert prepared["ok"] is True
    assert "要写入「mysqltools 权威指南」。" in prepared["text"]


@pytest.mark.django_db
def test_submitted_script_does_not_skip_the_entry_choice(monkeypatch):
    skill = _skill()
    opener = _opener({"tools/check.py": "print(1)\n", "tools/backup.py": "print(2)\n", "requirements.txt": "\n"})
    prepared = _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成技能包",
        skill_markdown="# demo\n",
        python_script="print(9)\n",
        requirements="pydantic\n",
    )
    assert prepared["ok"] is True
    assert prepared["question"] == "先选择哪一份？"
    assert "确认写入" not in prepared["options"]
    assert "用 Python 重写" not in prepared["text"]


@pytest.mark.django_db
def test_many_entries_are_listed_without_downloading_bodies(monkeypatch):
    skill = _skill()
    seen = []
    inner = _opener({"tools/check.py": "print(1)\n", "tools/backup.py": "print(2)\n"})

    def opener(url: str):
        seen.append(url)
        return inner(url)

    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert "tools/check.py" in prepared["options"]
    assert prepared["text"] == "仓库里有多份内容，先选择一份。这一步不写入技能包。"
    assert "tools/check.py" not in prepared["description"]
    assert not any(url.startswith("https://raw.githubusercontent.com/") for url in seen)


@pytest.mark.django_db
def test_download_budget_asks_for_a_subdirectory(monkeypatch):
    skill = _skill()
    inner = _opener({"README.md": "Java\n", "src/Main.java": "class Main {}\n"})
    jumped = {"on": False}

    def opener(url: str):
        if "/git/trees/" in url:
            jumped["on"] = True
        return inner(url)

    base = github_skill_source.time.monotonic()

    def clock():
        return base + (1000 if jumped["on"] else 0)

    monkeypatch.setattr(github_skill_source.time, "monotonic", clock)
    prepared = _prepare(monkeypatch, skill, opener, "请把 https://github.com/acme/demo 做成技能包", skill_markdown="")
    assert prepared["ok"] is False
    assert "请指定子目录" in prepared["text"]
    assert "class Main" not in prepared["text"]


@pytest.mark.django_db
def test_non_python_repo_does_not_send_source_to_the_model(monkeypatch):
    skill = _skill()
    big = "A" * 50000
    opener = _opener({"README.md": "说明\n", "src/Main.java": big, "src/Other.java": "TAIL_MARKER\n"})
    prepared = _prepare(
        monkeypatch,
        skill,
        opener,
        "请把 https://github.com/acme/demo 做成一个技能包",
        skill_markdown="",
    )
    assert prepared["ok"] is False
    assert prepared["code"] == "unusable"
    assert prepared["text"] == "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
    assert big not in prepared["text"]
    assert "TAIL_MARKER" not in prepared["text"]


def test_rewrite_reply_is_not_a_confirm_card():
    request = SimpleNamespace()
    mark_skill_package_rewrite_pending(request, {"ok": False, "text": "这个仓库没有可以直接运行的 Python 入口。\nclass Main {}\n1. 列目录"})
    assert skill_package_rewrite_pending(request) is True
    mark_skill_package_rewrite_pending(request, {"ok": False, "text": "确认卡片已发出，点击确认后才会写入技能包。"})
    assert skill_package_rewrite_pending(request) is False
    mark_skill_package_rewrite_pending(request, {"ok": True, "text": "请点「确认写入」或「放弃」。"})
    assert skill_package_rewrite_pending(request) is False
    mark_skill_package_rewrite_pending(request, {"ok": False, "text": "GitHub 暂时限制了继续读取公开仓库，请稍后再试。"})
    assert skill_package_rewrite_pending(request) is False
    mark_skill_package_rewrite_pending(request, {"ok": False, "code": "rewrite", "text": "还没有收到可运行的 Python。"})
    assert skill_package_rewrite_pending(request) is True
    mark_skill_package_rewrite_pending(None, {"ok": False, "text": "这个仓库没有可以直接运行的 Python 入口。"})


def _refuse_download(url):
    raise AssertionError(url)


@pytest.mark.django_db
def test_rewrite_followup_accepts_script_fields_without_rereading(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        skill_markdown="",
        description="查询目录",
        python_script="def run():\n    return 1\n",
        requirements="pydantic\n",
    )
    assert prepared["ok"] is True
    assert "scripts/main.py" in prepared["text"]
    assert "return 1" not in prepared["text"]
    assert "来源：https://github.com/acme/demo" in prepared["text"]
    assert "确认写入" in prepared["options"]
    assert "这些脚本是按该仓库的实现用 Python 重写的" in prepared["text"]
    assert "scripts/main.py" in [item["path"] for item in prepared["draft"]["files"]]


@pytest.mark.django_db
def test_rewrite_followup_accepts_a_fenced_script(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        description="查询目录",
        skill_markdown="查询目录。\n\n```python scripts/query.py\ndef query():\n    return []\n```\n",
        requirements="pydantic\n",
    )
    assert prepared["ok"] is True
    assert "scripts/query.py" in prepared["text"]
    assert "def query" not in prepared["text"]
    assert "scripts/query.py" in [item["path"] for item in prepared["draft"]["files"]]
    assert "```" not in prepared["draft"]["skill_markdown"]


@pytest.mark.django_db
def test_rewrite_followup_does_not_treat_prose_as_a_script(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        description="先说明用途，再 import 一下概念，最后给出步骤。",
        skill_markdown="这是一份设计说明，不是脚本。",
    )
    assert prepared["ok"] is False
    assert prepared["code"] == "rewrite"
    assert "python_script" in prepared["text"]
    assert "Java" not in prepared["text"]
    request = SimpleNamespace()
    mark_skill_package_rewrite_pending(request, prepared)
    assert skill_package_rewrite_pending(request) is True


@pytest.mark.django_db
def test_rewrite_followup_keeps_waiting_until_requirements_arrive(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        skill_markdown="",
        description="查询目录",
        python_script="def run():\n    return 1\n",
    )
    assert prepared["ok"] is False
    assert prepared["code"] == "rewrite"
    assert "requirements.txt" in prepared["text"]
    request = SimpleNamespace()
    mark_skill_package_rewrite_pending(request, prepared)
    assert skill_package_rewrite_pending(request) is True


def test_extract_turn_python_uses_the_last_script_and_ignores_prose():
    class AIMessage:
        def __init__(self, content):
            self.content = content

    assert extract_turn_python([AIMessage("当需要查询目录时使用")]) == ""
    found = extract_turn_python(
        [
            AIMessage("def old():\n    return 0\n"),
            AIMessage("当需要查询目录时使用"),
            AIMessage("def run():\n    return 1\n"),
        ]
    )
    assert found.startswith("def run")
    note_turn_python(found)
    assert consume_turn_python() == found
    assert consume_turn_python() == ""


@pytest.mark.django_db
def test_rewrite_keeps_the_script_until_requirements_arrive(monkeypatch):
    skill = _skill()
    monkeypatch.setattr(github_skill_source, "open_github", _refuse_download)
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "请把 https://github.com/acme/demo 做成一个技能包", authoring)
    request._skill_package_rewrite_pending = True
    common = {
        "name": "目录",
        "description": "查询目录",
        "triggers": ["目录"],
        "skill_markdown": "",
        "graph_request": request,
        "config": _config(request),
        "source_url": "https://github.com/acme/demo",
    }
    first = prepare_conversation_skill_package(**common, python_script="def run():\n    return 1\n")
    assert first["ok"] is False
    assert first["code"] == "rewrite"
    assert "scripts/main.py" in first["text"]
    second = prepare_conversation_skill_package(**common, requirements="pydantic\n")
    assert second["ok"] is True
    assert "scripts/main.py" in second["text"]
    assert "return 1" not in second["text"]
    assert "scripts/main.py" in [item["path"] for item in second["draft"]["files"]]
    assert "确认写入" in second["options"]


@pytest.mark.django_db
def test_rewrite_rejects_a_script_the_server_cannot_run(monkeypatch):
    skill = _skill()
    prepared = _prepare(
        monkeypatch,
        skill,
        _refuse_download,
        "请把 https://github.com/acme/demo 做成一个技能包",
        rewrite_pending=True,
        description="查询目录",
        skill_markdown="运行 scripts/jdbc_query.py 完成查询。",
        python_script="import jpype\n\ndef run():\n    jpype.startJVM()\n",
        requirements="# 仅用标准库，无第三方依赖\n",
    )
    assert prepared["ok"] is False
    assert prepared["code"] == "rewrite"
    assert "确认写入" not in prepared.get("options", [])
    assert "jdbc_query.py" in prepared["text"]
    assert "jpype" in prepared["text"]
    assert "pip" in prepared["text"]


@pytest.mark.django_db
def test_rewrite_accepts_a_pip_package_and_keeps_the_script_until_the_path_matches(monkeypatch):
    skill = _skill()
    monkeypatch.setattr(github_skill_source, "open_github", _refuse_download)
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "请把 https://github.com/acme/demo 做成一个技能包", authoring)
    request._skill_package_rewrite_pending = True
    common = {
        "name": "目录",
        "description": "查询目录",
        "triggers": ["目录"],
        "graph_request": request,
        "config": _config(request),
        "source_url": "https://github.com/acme/demo",
        "python_script": "import ldap3\n\ndef run():\n    return ldap3.__name__\n",
        "requirements": "ldap3\n",
    }
    first = prepare_conversation_skill_package(**common, skill_markdown="运行 scripts/missing.py。")
    assert first["ok"] is False
    assert first["code"] == "rewrite"
    assert "missing.py" in first["text"]
    assert "scripts/main.py" in first["text"]
    second = prepare_conversation_skill_package(**common, skill_markdown="运行 scripts/main.py。")
    assert second["ok"] is True
    assert "确认写入" in second["options"]
    assert "scripts/main.py" in [item["path"] for item in second["draft"]["files"]]


@pytest.mark.django_db
def test_rewrite_rejects_a_script_cut_by_the_output_limit(monkeypatch):
    skill = _skill()
    monkeypatch.setattr(github_skill_source, "open_github", _refuse_download)
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, "请把 https://github.com/acme/demo 做成一个技能包", authoring)
    request._skill_package_rewrite_pending = True
    request.max_output_tokens = 4000
    prepared = prepare_conversation_skill_package(
        name="目录",
        description="查询目录",
        triggers=["目录"],
        skill_markdown="",
        graph_request=request,
        config=_config(request),
        source_url="https://github.com/acme/demo",
        python_script="def run():\n" + ("    value = 1\n" * 3000),
    )
    assert prepared["ok"] is False
    assert prepared["code"] == "rewrite"
    assert "截断" in prepared["text"]
    assert "scripts/main.py" not in prepared["text"]


_COWSAY_PY = "MAX_WIDTH = 40\n\ndef say(text: str) -> str:\n    return text\n"
_COWSAY_PROJECT = '[project]\nname = "cowsay-python"\ndependencies = []\n'


def _github_turn(monkeypatch, skill, message, opener):
    monkeypatch.setattr(github_skill_source, "open_github", opener)
    authoring = authoring_context(_user(), "skill_test")
    request = _request(skill, message, authoring)
    result = SkillPackageDraft().prepare_github({"messages": []}, SimpleNamespace(config=_config(request)))
    return request, result


@pytest.mark.django_db
def test_public_python_library_confirms_before_the_model_writes(monkeypatch):
    skill = _skill()
    opener = _opener(
        {
            "README.md": "# cowsay\n\nASCII cows.\n",
            "cowsay.py": _COWSAY_PY,
            "pyproject.toml": _COWSAY_PROJECT,
        }
    )
    _request, result = _github_turn(monkeypatch, skill, "请把 https://github.com/acme/demo 转成技能包", opener)
    assert result["messages"]
    content = result["messages"][-1].content
    assert "要写入「" in content
    assert "scripts/cowsay.py" in content
    assert "def say" not in content
    assert "MAX_WIDTH" not in content
    assert "subprocess" not in content
    assert "pip install" not in content
    draft = peek_pending_question("thread:thread-1")["skill_package_draft"]
    script = next(item["content"] for item in draft["files"] if item["path"] == "scripts/cowsay.py")
    assert script == _COWSAY_PY
    labels = [item["label"] if isinstance(item, dict) else item for item in peek_pending_question("thread:thread-1")["options"]]
    assert "确认写入" in labels


@pytest.mark.django_db
def test_private_github_stops_before_the_model_invents_a_package(monkeypatch):
    skill = _skill()
    _request, result = _github_turn(
        monkeypatch,
        skill,
        "请把 https://github.com/acme/demo 转成技能包",
        _opener({}, private=True),
    )
    assert result["messages"]
    assert result["messages"][-1].content == "当前只能读取公开的 GitHub 仓库，平台没有保存可用的仓库凭证。"
    assert peek_pending_question("thread:thread-1") is None


@pytest.mark.django_db
def test_github_without_python_stops_without_the_readme_body(monkeypatch):
    skill = _skill()
    request, result = _github_turn(
        monkeypatch,
        skill,
        "请把 https://github.com/acme/demo 转成技能包",
        _opener({"README.md": "# notes\nBODY_SENTINEL\n"}),
    )
    assert result["messages"]
    assert result["messages"][-1].content == "当前只会安装 Python 依赖，这个项目不能在技能里直接跑。"
    assert "BODY_SENTINEL" not in result["messages"][-1].content
    assert skill_package_rewrite_pending(request) is False
    assert peek_pending_question("thread:thread-1") is None


@pytest.mark.django_db
def test_github_url_without_a_skill_request_is_left_alone(monkeypatch):
    skill = _skill()

    def boom(url):
        raise AssertionError(url)

    _request, result = _github_turn(monkeypatch, skill, "看下 https://github.com/acme/demo 的代码", boom)
    assert result is None
    assert peek_pending_question("thread:thread-1") is None
