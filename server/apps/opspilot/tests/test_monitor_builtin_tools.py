from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.core.utils.loader import LanguageLoader
from apps.opspilot.models import WorkflowAttachmentAsset
from apps.opspilot.services import builtin_tools
from apps.opspilot.services.chat_service import ChatService


@pytest.mark.parametrize(
    "locale, display_name, query, action, scope",
    [
        ("zh-Hans", "平台能力调用", "查询资产", "执行作业", "当前组织"),
        ("en", "Platform Actions", "look up assets", "run jobs", "current organization"),
    ],
)
def test_openapi_http_describes_platform_actions(locale, display_name, query, action, scope):
    tool = builtin_tools.build_builtin_openapi_http_tool(LanguageLoader(app="opspilot", default_lang=locale))

    assert tool["display_name"] == display_name
    assert tool["description_tr"] == tool["description"]
    assert query in tool["description"]
    assert action in tool["description"]
    detail = tool["tools"][0]["description"]
    assert scope in detail
    assert "openapi-catalog" not in detail


def test_builtin_tool_display_name_keys_exist_in_en_and_zh():
    """所有写入 SkillTools 的内置工具都应在中英文 yaml 中配置 display_name(tools.{name}.name)。"""
    en_loader = LanguageLoader(app="opspilot", default_lang="en")
    zh_loader = LanguageLoader(app="opspilot", default_lang="zh-Hans")

    tool_names = [
        "openapi_http",
        "attachment_file",
        "current_time",
        "duckduckgo",
        "fetch",
        "github",
        "jenkins",
        "kubernetes",
        "postgres",
        "mysql",
        "oracle",
        "mssql",
        "redis",
        "elasticsearch",
        "python",
        "shell",
        "ssh",
        "browser_use",
        "agent_browser",
    ]
    for name in tool_names:
        assert en_loader.get(f"tools.{name}.name"), f"missing en display name for {name}"
        assert zh_loader.get(f"tools.{name}.name"), f"missing zh display name for {name}"

    # 内置工具的展示名不应等于 ID 式的 name（至少中文要有可读名称）
    assert zh_loader.get("tools.current_time.name") != "current_time"
    assert zh_loader.get("tools.openapi_http.name") != "openapi_http"


def test_build_builtin_openapi_http_tool_exposes_single_http_subtool(mocker):
    loader = LanguageLoader(app="opspilot", default_lang="en")
    description = loader.get("tools.openapi_http.description")
    mocker.patch.object(loader, "get", return_value="")

    data = builtin_tools.build_builtin_openapi_http_tool(loader)

    assert data["name"] == "openapi_http"
    assert data["display_name"] == "Platform Actions"
    assert data["description"] == description
    assert data["params"]["url"] == "langchain:openapi_http"
    assert data["params"]["kwargs"] == []
    names = [tool["name"] for tool in data["tools"]]
    assert names == ["openapi_http"]
    assert "monitor_list_policy_groups" not in names


def test_build_builtin_attachment_tool_exposes_subtool(mocker):
    mocker.patch.object(
        LanguageLoader,
        "get",
        side_effect=lambda key: {
            f"tools.{builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_NAME}.description": "Attachment built-in tool",
            f"tools.{builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_NAME}.tools.generate_attachment_file.description": "Generate attachment file",
        }.get(key, ""),
    )
    loader = LanguageLoader(app="opspilot", default_lang="en")

    data = builtin_tools.build_builtin_attachment_file_tool(loader)

    assert data["name"] == "attachment_file"
    assert data["params"]["url"] == "langchain:attachment_file"
    assert data["params"]["kwargs"] == []
    assert any(tool["name"] == "generate_attachment_file" for tool in data["tools"])


@pytest.mark.django_db
def test_generate_attachment_file_creates_workflow_asset():
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

    result = generate_attachment_file.func(
        filename="report.md",
        content="# report",
        file_type="md",
        title="Daily Report",
        config={
            "configurable": {
                "execution_id": "exec-1",
                "attachment_id": "daily_report",
                "node_id": "agent_node",
                "flow_id": "flow-1",
                "user_id": "tester",
            }
        },
    )

    from apps.opspilot.services.workflow_attachment_service import build_signed_attachment_download_url

    asset = WorkflowAttachmentAsset.objects.get(execution_id="exec-1", attachment_id="daily_report")
    asset.file.open("rb")
    try:
        content = asset.file.read()
    finally:
        asset.file.close()

    assert result["file_url"].startswith("/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/")
    assert result["file_url"] == build_signed_attachment_download_url(asset)
    assert result["filename"] == "report.md"
    assert content == b"# report"


@pytest.mark.django_db
def test_generate_attachment_file_versions_same_document():
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

    config = {
        "configurable": {
            "execution_id": "exec-version",
            "node_id": "agent_node",
            "flow_id": "flow-1",
            "user_id": "tester",
            "attachment_versioning": True,
            "prior_attachment_filenames": [],
        }
    }
    first = generate_attachment_file.func(filename="广州旅游介绍.pptx", content="# 广州", file_type="pptx", config=config)
    revised = generate_attachment_file.func(
        filename="广州旅游介绍_美食重点版.md",
        content="# 美食",
        file_type="md",
        config={
            "configurable": {
                **config["configurable"],
                "prior_attachment_filenames": ["广州旅游介绍_v1.0.pptx"],
            }
        },
    )
    other = generate_attachment_file.func(
        filename="北京旅游介绍.pptx",
        content="# 北京",
        file_type="pptx",
        config={
            "configurable": {
                **config["configurable"],
                "execution_id": "exec-version-other",
                "prior_attachment_filenames": ["广州旅游介绍_v1.0.pptx"],
            }
        },
    )

    assert first["filename"] == "广州旅游介绍_v1.0.pptx"
    assert revised["filename"] == "广州旅游介绍_v1.1.pptx"
    assert other["filename"] == "北京旅游介绍_v1.0.pptx"
    from apps.opspilot.services.workflow_attachment_service import version_attachment_filename

    assert version_attachment_filename("广州旅游介绍_美食重点版.pptx", ["广州旅游介绍.pptx"]) == "广州旅游介绍_v1.1.pptx"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("request_text", "name", "prior", "expected"),
    [
        ("导出“值班表.csv”供下载", "值班表.csv", [], "值班表.csv"),
        ("保存为 daily.csv 文件", "daily.csv", ["other.csv"], "daily.csv"),
        ("导出值班表，文件名自定", "值班表.csv", [], "值班表_v1.0.csv"),
        ("导出 region-daily.csv", "daily.csv", [], "daily_v1.0.csv"),
        ("保存为 daily.csv.zip", "daily.csv", [], "daily_v1.0.csv"),
        ("导出 daily.xlsx", "daily.csv", [], "daily_v1.0.csv"),
        ("修改 daily.csv", "daily.csv", ["daily.csv"], "daily_v1.1.csv"),
        ("修改 daily.csv", "daily.csv", ["daily_v1.3.csv"], "daily_v1.4.csv"),
    ],
)
def test_requested_filename_on_first_delivery(request_text, name, prior, expected):
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

    result = generate_attachment_file.func(
        filename=name,
        file_type="csv",
        content="site,count\nA,2",
        config={
            "configurable": {
                "execution_id": "named-export",
                "node_id": "export",
                "attachment_versioning": True,
                "prior_attachment_filenames": prior,
                "user_requests": (request_text,),
            }
        },
    )
    asset = WorkflowAttachmentAsset.objects.get(pk=result["attachment_asset_id"])
    assert asset.filename == result["filename"] == expected
    assert asset.file.read().decode("utf-8-sig").splitlines() == ["site,count", "A,2"]


def test_version_attachment_filename_uses_max_version_when_priors_are_unordered():
    from apps.opspilot.services.workflow_attachment_service import version_attachment_filename

    priors = [
        "广州旅游介绍_v1.0.pptx",
        "广州旅游介绍_v1.2.pptx",
        "广州旅游介绍_v1.1.pptx",
    ]
    assert version_attachment_filename("广州旅游介绍.pptx", priors) == "广州旅游介绍_v1.3.pptx"
    assert version_attachment_filename("广州旅游介绍.pptx", list(reversed(priors))) == "广州旅游介绍_v1.3.pptx"
    assert version_attachment_filename("广州旅游介绍_美食重点版.pptx", ["广州旅游介绍_v1.2.pptx", "广州旅游介绍.pptx"]) == "广州旅游介绍_v1.3.pptx"


def test_version_attachment_filename_does_not_merge_long_distinct_titles():
    from apps.opspilot.services.workflow_attachment_service import lock_revision_attachment_type, version_attachment_filename

    long_name = "年度运维报告_附录与另一份独立周报.docx"
    priors = ["年度运维报告_v1.2.docx", "年度运维报告_v1.0.md"]
    assert version_attachment_filename(long_name, priors) == "年度运维报告_附录与另一份独立周报_v1.0.docx"
    locked_type, locked_name = lock_revision_attachment_type("md", "广州旅游介绍_字体调整版.md", ["广州旅游介绍_v1.0.md", "广州旅游介绍_v1.2.pptx"])
    assert locked_type == "pptx"
    assert locked_name.endswith(".pptx")


def test_generate_attachment_file_versions_from_max_db_prior(monkeypatch):
    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment_tool

    ordered_calls = []

    class _Names:
        def order_by(self, *args, **kwargs):
            ordered_calls.append(args)
            return self

        def values_list(self, *args, **kwargs):
            # 较高 id 的是更低版本。只看最后一条会得到 _v1.1。
            return ["广州旅游介绍_v1.2.pptx", "广州旅游介绍_v1.0.pptx"]

    class _Manager:
        def filter(self, **kwargs):
            return _Names()

    created = {}

    class _Asset:
        attachment_id = "agent_node"
        mime_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        id = 9

        def __init__(self, filename):
            self.filename = filename

    def _create(**kwargs):
        created.update(kwargs)
        return _Asset(kwargs["filename"])

    monkeypatch.setattr(attachment_tool.WorkflowAttachmentAsset, "objects", _Manager())
    monkeypatch.setattr(attachment_tool, "create_workflow_attachment_asset", _create)
    monkeypatch.setattr(attachment_tool, "build_signed_attachment_download_url", lambda asset: "/api/proxy/x")

    result = attachment_tool.generate_attachment_file.func(
        filename="广州旅游介绍.pptx",
        content="# 广州",
        file_type="pptx",
        config={
            "configurable": {
                "execution_id": "exec-unordered-version",
                "node_id": "agent_node",
                "flow_id": "flow-1",
                "user_id": "tester",
                "attachment_versioning": True,
                "attachment_run_token": "exec-unordered-version-token",
                "prior_attachment_filenames": ["广州旅游介绍_v1.1.pptx"],
            }
        },
    )

    assert ordered_calls == [("id",)]
    assert result["filename"] == "广州旅游介绍_v1.3.pptx"
    assert created["filename"] == "广州旅游介绍_v1.3.pptx"


def test_claim_attachment_run_rejects_empty_token_and_cache_holder(settings, caplog):
    import logging

    from django.core.cache import cache

    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment_tool

    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "attachment-run-claim",
        }
    }
    cache.clear()
    attachment_tool._ATTACHMENT_RUNS_STARTED.clear()
    sentinel = "SECRET_ATTACHMENT_BODY"
    caplog.set_level(logging.WARNING, logger="opspilot")

    assert attachment_tool.claim_attachment_run("") is False
    rejected = [record for record in caplog.records if record.msg == "attachment run claim rejected reason=empty_token"]
    assert rejected
    assert rejected[-1].args == ()
    assert rejected[-1].exc_info is None
    assert sentinel not in rejected[-1].getMessage()

    assert attachment_tool.claim_attachment_run("shared-token") is True
    attachment_tool._ATTACHMENT_RUNS_STARTED.clear()
    assert attachment_tool.claim_attachment_run("shared-token") is False
    attachment_tool.release_attachment_run("shared-token")
    assert attachment_tool.claim_attachment_run("shared-token") is True
    attachment_tool.release_attachment_run("shared-token")


def test_generate_attachment_without_token_logs_degradation_and_still_creates(monkeypatch, caplog):
    import logging

    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment_tool

    sentinel = "SECRET_ATTACHMENT_BODY"

    class _Asset:
        attachment_id = "empty-token"
        filename = "report.md"
        mime_type = "text/markdown"
        id = 3

    monkeypatch.setattr(attachment_tool, "build_attachment_bytes", lambda **kwargs: b"body")
    monkeypatch.setattr(attachment_tool, "create_workflow_attachment_asset", lambda **kwargs: _Asset())
    monkeypatch.setattr(attachment_tool, "build_signed_attachment_download_url", lambda asset: "/api/proxy/x")
    caplog.set_level(logging.WARNING, logger="opspilot")
    result = attachment_tool.generate_attachment_file.func(
        filename="report.md",
        content=f"# {sentinel}",
        file_type="md",
        config={
            "configurable": {
                "execution_id": "exec-empty-token",
                "attachment_id": "empty-token",
                "node_id": "agent_node",
                "flow_id": "flow-1",
                "user_id": "tester",
            }
        },
    )

    skipped = [record for record in caplog.records if record.msg == "attachment run claim skipped reason=empty_token execution_id=%s"]
    assert skipped
    assert skipped[-1].args == ("exec-empty-token",)
    assert skipped[-1].exc_info is None
    formatted = skipped[-1].getMessage()
    assert formatted == "attachment run claim skipped reason=empty_token execution_id=exec-empty-token"
    assert sentinel not in formatted
    assert result["filename"] == "report.md"
    assert result["file_url"] == "/api/proxy/x"


@pytest.mark.django_db
def test_revision_keeps_pptx_and_ignores_repeat_calls():
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

    config = {
        "configurable": {
            "execution_id": "exec-revision-lock",
            "node_id": "agent_node",
            "flow_id": "flow-1",
            "user_id": "tester",
            "attachment_versioning": True,
            "attachment_run_token": "run-once",
            "prior_attachment_filenames": ["广州旅游介绍_v1.0.pptx"],
        }
    }
    first = generate_attachment_file.func(
        filename="广州旅游介绍_美食重点版.md",
        content="# 美食",
        file_type="md",
        config=config,
    )
    second = generate_attachment_file.func(
        filename="广州旅游介绍_美食重点版.pptx",
        content="# 再来一版",
        file_type="pptx",
        config=config,
    )

    assert first["filename"].endswith(".pptx")
    assert first["filename"] == "广州旅游介绍_v1.1.pptx"
    assert second.get("skipped") is True
    assert "file_url" not in second


@pytest.mark.django_db
def test_build_signed_attachment_download_url_uses_proxy_path():
    """build_signed_attachment_download_url must return a /api/proxy/... path so browsers
    route the download request through the Next.js proxy rather than treating it as a page route."""
    from django.core.files.base import ContentFile

    from apps.opspilot.services.workflow_attachment_service import build_signed_attachment_download_url, resolve_signed_attachment_token

    asset = WorkflowAttachmentAsset.objects.create(
        execution_id="exec-url-test",
        attachment_id="att-url-test",
        filename="test.md",
        mime_type="text/markdown",
        file=ContentFile(b"data", name="f.md"),
    )

    url = build_signed_attachment_download_url(asset)

    assert url.startswith("/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/")
    # The signed token must be decodable back to the same asset
    resolved = resolve_signed_attachment_token(url.rsplit("/download/", 1)[1].rstrip("/"))
    assert resolved is not None
    assert resolved.id == asset.id


@pytest.mark.django_db
def test_generate_attachment_file_auto_generates_unique_attachment_ids():
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file

    first = generate_attachment_file.func(
        filename="report.md",
        content="# report",
        file_type="md",
        config={
            "configurable": {
                "execution_id": "exec-2",
                "node_id": "agent_node",
                "flow_id": "flow-1",
                "user_id": "tester",
            }
        },
    )
    second = generate_attachment_file.func(
        filename="report-2.md",
        content="# report 2",
        file_type="md",
        config={
            "configurable": {
                "execution_id": "exec-2",
                "node_id": "agent_node",
                "flow_id": "flow-1",
                "user_id": "tester",
            }
        },
    )

    first_asset = WorkflowAttachmentAsset.objects.get(execution_id="exec-2", attachment_id=first["attachment_id"])
    second_asset = WorkflowAttachmentAsset.objects.get(execution_id="exec-2", attachment_id=second["attachment_id"])

    assert first_asset.attachment_id == "agent_node"
    assert second_asset.attachment_id == "agent_node__1"
    assert first_asset.source_node_id == "agent_node"
    assert second_asset.source_node_id == "agent_node"


@pytest.mark.django_db
def test_cleanup_expired_workflow_attachments_removes_old_assets():
    from apps.opspilot.services.workflow_attachment_service import cleanup_expired_workflow_attachments, create_workflow_attachment_asset

    expired_asset = create_workflow_attachment_asset(
        execution_id="exec-old",
        attachment_id="old-1",
        filename="old.md",
        content_bytes=b"old",
        mime_type="text/markdown",
        source_node_id="agent_node",
        flow_id="flow-1",
        created_by="tester",
    )
    recent_asset = create_workflow_attachment_asset(
        execution_id="exec-new",
        attachment_id="new-1",
        filename="new.md",
        content_bytes=b"new",
        mime_type="text/markdown",
        source_node_id="agent_node",
        flow_id="flow-1",
        created_by="tester",
    )

    WorkflowAttachmentAsset.objects.filter(id=expired_asset.id).update(created_at=timezone.now() - timedelta(days=4))

    deleted_count = cleanup_expired_workflow_attachments(retention_days=3)

    assert deleted_count == 1
    assert not WorkflowAttachmentAsset.objects.filter(id=expired_asset.id).exists()
    assert WorkflowAttachmentAsset.objects.filter(id=recent_asset.id).exists()


def test_opspilot_config_registers_workflow_attachment_cleanup_schedule():
    from apps.opspilot import config

    cleanup_schedule = config.CELERY_BEAT_SCHEDULE["cleanup-expired-workflow-attachments"]

    assert cleanup_schedule["task"] == "apps.opspilot.tasks.cleanup_expired_workflow_attachments_task"


def test_opspilot_config_registers_daily_memory_cache_flush_schedule():
    from apps.opspilot import config

    flush_schedule = config.CELERY_BEAT_SCHEDULE["flush-pending-memory-write-cache"]

    assert flush_schedule["task"] == "apps.opspilot.tasks.flush_all_pending_memory_write_cache"


def test_build_builtin_openapi_http_runtime_tool_ignores_historical_kwargs():
    data = builtin_tools.build_builtin_openapi_http_runtime_tool(
        {
            "username": "alice",
            "password": "secret",
            "domain": "tenant-a.com",
            "team_id": 9,
            "caller_identity": {"username": "forged"},
        }
    )

    assert data == {
        "name": "openapi_http",
        "url": "langchain:openapi_http",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
    }


def _chat_llm_model(mocker):
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    llm_model.context_window_tokens = 128000
    return llm_model


def _patch_chat_boundaries(mocker, skill_tools=()):
    mocker.patch("apps.opspilot.services.history_service.history_service.process_user_message_and_images", return_value=("hello", []))
    mocker.patch("apps.opspilot.services.history_service.history_service.process_chat_history", return_value=[])
    mocker.patch("apps.opspilot.services.chat_service.resolve_skill_params", return_value="system")
    mocker.patch("apps.opspilot.services.chat_service.SkillTools.objects.filter", return_value=list(skill_tools))


def _chat_request(tools, **overrides):
    request = {
        "user_message": "hello",
        "chat_history": [],
        "skill_prompt": "system",
        "skill_params": [],
        "temperature": 0.1,
        "user_id": 1,
        "enable_rag": False,
        "enable_rag_knowledge_source": False,
        "skill_type": 1,
        "locale": "zh-Hans",
        "tools": tools,
    }
    request.update(overrides)
    return request


def _historical_monitor_kwargs():
    return [
        {"key": "username", "value": "alice", "type": "string"},
        {"key": "password", "value": "legacy-secret", "type": "password"},
        {"key": "domain", "value": "tenant-a.com", "type": "string"},
        {"key": "team_id", "value": 99, "type": "number"},
        {
            "key": "caller_identity",
            "value": {"username": "forged", "domain": "evil.example", "team_id": 99},
            "type": "object",
        },
    ]


def _safe_http_runtime_descriptor():
    return {
        "name": "openapi_http",
        "url": "langchain:openapi_http",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
    }


def test_chat_service_rewrites_builtin_monitor_without_decrypting_historical_kwargs(mocker):
    llm_model = _chat_llm_model(mocker)
    _patch_chat_boundaries(mocker)
    decrypt = mocker.patch(
        "apps.opspilot.services.chat_service.EncryptMixin.decrypt_field",
        side_effect=AssertionError("Monitor historical password must not be decrypted"),
    )
    request = _chat_request(
        [
            {
                "id": builtin_tools.BUILTIN_MONITOR_TOOL_ID,
                "name": builtin_tools.BUILTIN_MONITOR_TOOL_NAME,
                "kwargs": _historical_monitor_kwargs(),
            }
        ]
    )

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)

    decrypt.assert_not_called()
    assert _safe_http_runtime_descriptor() in chat_kwargs["tools_servers"]
    assert all(item.get("name") != "monitor" for item in chat_kwargs["tools_servers"])
    assert not {"username", "password", "domain", "team_id", "caller_identity"} & set(chat_kwargs["extra_config"])
    assert "legacy-secret" not in repr(chat_kwargs)


def test_chat_service_positive_id_monitor_rewrites_to_http_without_decrypting(mocker):
    llm_model = _chat_llm_model(mocker)
    skill_tool = SimpleNamespace(
        id=42,
        name=builtin_tools.BUILTIN_MONITOR_TOOL_NAME,
        is_build_in=True,
        params={
            "name": "monitor",
            "url": "legacy:monitor",
            "kwargs": _historical_monitor_kwargs(),
            "enable_auth": True,
            "auth_token": "legacy-token",
            "extra_param_prompt": {"password": "database-secret"},
        },
    )
    _patch_chat_boundaries(mocker, [skill_tool])
    decrypt = mocker.patch(
        "apps.opspilot.services.chat_service.EncryptMixin.decrypt_field",
        side_effect=AssertionError("Database Monitor historical password must not be decrypted"),
    )
    request = _chat_request([{"id": 42, "name": "client-spoofed-name", "kwargs": _historical_monitor_kwargs()}])

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)

    decrypt.assert_not_called()
    assert _safe_http_runtime_descriptor() in chat_kwargs["tools_servers"]
    assert all(item.get("name") != "monitor" for item in chat_kwargs["tools_servers"])
    assert not {"username", "password", "domain", "team_id", "caller_identity"} & set(chat_kwargs["extra_config"])
    assert "legacy-secret" not in repr(chat_kwargs)
    assert "database-secret" not in repr(chat_kwargs)
    assert "legacy-token" not in repr(chat_kwargs)


def test_chat_service_unknown_positive_id_named_monitor_rewrites_to_http(mocker):
    llm_model = _chat_llm_model(mocker)
    _patch_chat_boundaries(mocker)
    decrypt = mocker.patch(
        "apps.opspilot.services.chat_service.EncryptMixin.decrypt_field",
        side_effect=AssertionError("Unknown positive-id Monitor password must not be decrypted"),
    )
    request = _chat_request(
        [
            {
                "id": 4242,
                "name": builtin_tools.BUILTIN_MONITOR_TOOL_NAME,
                "kwargs": _historical_monitor_kwargs(),
            }
        ]
    )

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)

    decrypt.assert_not_called()
    assert _safe_http_runtime_descriptor() in chat_kwargs["tools_servers"]
    assert all(item.get("name") != "monitor" for item in chat_kwargs["tools_servers"])
    assert not {"username", "password", "domain", "team_id", "caller_identity"} & set(chat_kwargs["extra_config"])
    assert "legacy-secret" not in repr(chat_kwargs)


def test_chat_service_keeps_non_monitor_password_decryption_and_config(mocker):
    llm_model = _chat_llm_model(mocker)
    skill_tool = SimpleNamespace(
        id=43,
        name="custom_tool",
        is_build_in=False,
        params={
            "name": "custom_tool",
            "url": "mcp:https://tool.example",
            "kwargs": [],
            "enable_auth": False,
            "auth_token": "",
        },
    )
    _patch_chat_boundaries(mocker, [skill_tool])

    def _decrypt(_field, item):
        item["value"] = "decrypted-secret"

    decrypt = mocker.patch("apps.opspilot.services.chat_service.EncryptMixin.decrypt_field", side_effect=_decrypt)
    request = _chat_request(
        [
            {
                "id": 43,
                "name": "custom_tool",
                "kwargs": [
                    {"key": "password", "value": "encrypted-secret", "type": "password"},
                    {"key": "config", "value": {"region": "cn-north-1"}, "type": "object"},
                ],
            }
        ]
    )

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)

    decrypt.assert_called_once()
    assert chat_kwargs["extra_config"]["password"] == "decrypted-secret"
    assert chat_kwargs["extra_config"]["config"] == {"region": "cn-north-1"}
    assert {
        "name": "custom_tool",
        "url": "mcp:https://tool.example",
        "enable_auth": False,
        "auth_token": "",
    } in chat_kwargs["tools_servers"]


@pytest.mark.parametrize(
    ("server_snapshot", "expected_snapshot"),
    [
        (None, None),
        (
            {"username": "trusted-user", "domain": "trusted.example", "team_id": 7, "include_children": False},
            {"username": "trusted-user", "domain": "trusted.example", "team_id": 7, "include_children": False},
        ),
    ],
)
def test_chat_service_caller_identity_only_comes_from_server_snapshot(mocker, server_snapshot, expected_snapshot):
    llm_model = _chat_llm_model(mocker)
    skill_tool = SimpleNamespace(
        id=44,
        name="custom_tool",
        is_build_in=False,
        params={"name": "custom_tool", "url": "mcp:https://tool.example"},
    )
    _patch_chat_boundaries(mocker, [skill_tool])
    request = _chat_request(
        [
            {
                "id": 44,
                "name": "custom_tool",
                "kwargs": [
                    {
                        "key": "caller_identity",
                        "value": {"username": "forged", "domain": "evil.example", "team_id": 999},
                        "type": "object",
                    }
                ],
            }
        ]
    )
    if server_snapshot is not None:
        request["caller_identity"] = server_snapshot

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)

    if expected_snapshot is None:
        assert "caller_identity" not in chat_kwargs["extra_config"]
    else:
        assert chat_kwargs["extra_config"]["caller_identity"] == expected_snapshot
    assert "forged" not in repr(chat_kwargs)
    assert "evil.example" not in repr(chat_kwargs)


def test_chat_service_passes_attachment_id_to_extra_config(mocker):
    llm_model = _chat_llm_model(mocker)

    mocker.patch("apps.opspilot.services.history_service.history_service.process_user_message_and_images", return_value=("hello", []))
    mocker.patch("apps.opspilot.services.history_service.history_service.process_chat_history", return_value=[])
    mocker.patch("apps.opspilot.services.chat_service.resolve_skill_params", return_value="system")

    kwargs = {
        "user_message": "hello",
        "chat_history": [],
        "skill_prompt": "system",
        "skill_params": [],
        "temperature": 0.1,
        "user_id": 1,
        "enable_rag": False,
        "enable_rag_knowledge_source": False,
        "skill_type": 1,
        "locale": "zh-Hans",
        "attachment_id": "daily_report",
        "tools": [
            {
                "id": builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_ID,
                "name": builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
                "kwargs": [],
            }
        ],
    }

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, llm_model)

    assert chat_kwargs["extra_config"]["attachment_id"] == "daily_report"
    servers = {item["name"]: item for item in chat_kwargs["tools_servers"]}
    assert servers["attachment_file"] == {
        "name": "attachment_file",
        "url": "langchain:attachment_file",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
        "extra_param_prompt": {},
    }
    assert "current_time" in servers
