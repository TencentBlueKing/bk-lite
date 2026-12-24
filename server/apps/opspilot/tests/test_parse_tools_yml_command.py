"""parse_tools_yml：元数据转换、密码字段映射、内置工具落库。"""
import uuid
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from apps.opspilot.management.commands.parse_tools_yml import Command
from apps.opspilot.management.commands.retire_kubernetes_data_collection import retire_kubernetes_data_collection
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
from apps.opspilot.models import LLMSkill, SkillPackage, SkillTools
from apps.opspilot.services.asset_tags import apply_fallback_tool_tags, system_tags_for_tool
from apps.opspilot.viewsets.llm_view import SkillToolsViewSet

pytestmark = pytest.mark.django_db


def test_convert_to_target_format_maps_password_and_types():
    cmd = Command()
    result = cmd.convert_to_target_format(
        [
            {
                "name": "mysql",
                "description": "MySQL 工具",
                "constructor": "apps.tools.mysql",
                "tools": ["query"],
                "constructor_parameters": [
                    {"name": "host", "type": "string", "required": True, "description": "地址"},
                    {"name": "password", "type": "string", "required": True, "description": "密码"},
                    {"name": "port", "type": "integer", "required": False, "description": "端口"},
                    {"name": "", "type": "string"},
                ],
            }
        ]
    )
    assert result[0]["id"] == "mysql"
    params = result[0]["params"]
    assert params["password"]["type"] == "password"
    assert params["host"]["type"] == "string"
    assert params["port"]["type"] == "integer"
    assert "" not in params


def test_save_to_database_creates_and_updates_builtin_tools():
    cmd = Command()
    toolkit_id = f"redis-kit-{uuid.uuid4().hex[:8]}"
    toolkits = [
        {
            "id": toolkit_id,
            "name": toolkit_id,
            "description": "Redis",
            "tools": ["get", "set"],
            "params": {
                "host": {"type": "string", "required": True, "description": "h"},
                "pwd": {"type": "password", "required": True, "description": "p"},
                "enabled": {"type": "boolean", "required": False, "description": "e"},
            },
        }
    ]
    cmd.save_to_database(toolkits)
    obj = SkillTools.objects.get(name=toolkit_id, is_build_in=True)
    assert obj.team == [1]
    keys = {i["key"]: i for i in obj.params["kwargs"]}
    assert keys["pwd"]["type"] == "password"
    assert keys["host"]["type"] == "text"
    assert keys["enabled"]["type"] == "checkbox"
    assert obj.params["url"] == f"langchain:{toolkit_id}"

    toolkits[0]["description"] = "Redis 更新"
    cmd.save_to_database(toolkits)
    obj.refresh_from_db()
    assert obj.description == "Redis 更新"


def test_sync_sets_system_tags_and_keeps_user_tags():
    cmd = Command()
    SkillTools.objects.create(
        name="openapi_http",
        description="old",
        is_build_in=True,
        tags=["other", "search"],
        user_tags=["机房"],
        system_tags=["stale"],
        team=[1],
    )
    for retired in ("alerts", "log", "cmdb", "job_mgmt", "monitor"):
        SkillTools.objects.create(name=retired, description="retired", is_build_in=True, team=[1])
    cmd.save_to_database(
        [
            {
                "id": name,
                "name": name,
                "description": name,
                "tools": [],
                "params": {},
            }
            for name in (
                "openapi_http",
                "mysql",
                "oracle",
                "mssql",
                "postgres",
                "redis",
                "elasticsearch",
                "kubernetes",
                "jenkins",
                "ssh",
                "shell",
                "activedirectory",
                "duckduckgo",
                "fetch",
                "github",
                "browser_use",
                "agent_browser",
                "current_time",
                "python",
                "attachment_file",
                "ops_analysis_dashboard",
                "mlops",
            )
        ]
    )
    expected = {
        "openapi_http": ["platform_app"],
        "mysql": ["database"],
        "oracle": ["database"],
        "mssql": ["database"],
        "postgres": ["database"],
        "redis": ["database"],
        "elasticsearch": ["database"],
        "kubernetes": ["container"],
        "jenkins": ["release"],
        "ssh": ["host_identity"],
        "shell": ["host_identity"],
        "activedirectory": ["host_identity"],
        "duckduckgo": ["retrieval"],
        "fetch": ["retrieval"],
        "github": ["retrieval"],
        "browser_use": ["retrieval"],
        "agent_browser": ["retrieval"],
        "current_time": ["general"],
        "python": ["general"],
        "attachment_file": ["general"],
        "ops_analysis_dashboard": ["general", "platform_app"],
        "mlops": ["platform_app"],
    }
    for name, system_tags in expected.items():
        assert system_tags_for_tool(name) == system_tags
        obj = SkillTools.objects.get(name=name, is_build_in=True)
        assert obj.system_tags == system_tags
        if name != "openapi_http":
            assert obj.user_tags == []
    http_tool = SkillTools.objects.get(name="openapi_http", is_build_in=True)
    assert http_tool.user_tags == ["机房"]
    assert "other" not in http_tool.user_tags
    assert "search" not in http_tool.user_tags
    assert not SkillTools.objects.filter(name__in=("alerts", "log", "cmdb", "job_mgmt", "monitor"), is_build_in=True).exists()

    http_tool.system_tags = ["stale"]
    http_tool.save(update_fields=["system_tags"])
    cmd.save_to_database([{"id": "openapi_http", "name": "openapi_http", "description": "OpenAPI", "tools": [], "params": {}}])
    http_tool.refresh_from_db()
    assert http_tool.system_tags == ["platform_app"]
    assert http_tool.user_tags == ["机房"]


def test_fallback_tool_tags_include_platform_app_before_persist():
    mlops = apply_fallback_tool_tags({"name": "mlops"})
    assert mlops["system_tags"] == ["platform_app"]
    assert mlops["tags"] == ["platform_app"]
    assert mlops["user_tags"] == []

    openapi_http = apply_fallback_tool_tags({"name": "openapi_http"})
    assert openapi_http["system_tags"] == ["platform_app"]
    assert openapi_http["tags"] == ["platform_app"]
    assert openapi_http["user_tags"] == []


def test_sync_removes_retired_kubernetes_data_collection_tool():
    SkillTools.objects.create(
        name="kubernetes_data_collection",
        description="旧数据采集卡片",
        is_build_in=True,
        team=[1],
        params={"url": "langchain:kubernetes_data_collection", "name": "kubernetes_data_collection", "kwargs": []},
    )

    Command().save_to_database([{"id": "kubernetes", "name": "kubernetes", "description": "Kubernetes", "tools": [], "params": {}}])

    assert not SkillTools.objects.filter(name="kubernetes_data_collection").exists()
    assert SkillTools.objects.filter(name="kubernetes", is_build_in=True).exists()


def test_command_points_existing_collection_selection_at_kubernetes():
    collection = SkillTools.objects.create(
        name="kubernetes_data_collection",
        description="旧数据采集卡片",
        is_build_in=True,
        team=[1],
        params={"url": "langchain:kubernetes_data_collection", "name": "kubernetes_data_collection", "kwargs": []},
    )
    kubernetes = SkillTools.objects.create(
        name="kubernetes",
        description="Kubernetes",
        is_build_in=True,
        team=[1],
        params={"url": "langchain:kubernetes", "name": "kubernetes", "kwargs": []},
    )
    skill = LLMSkill.objects.create(
        name="collector-both",
        team=[1],
        usage_team=[1],
        tools=[
            {"id": collection.id, "name": "kubernetes_data_collection", "kwargs": [{"key": "kubernetes_instances", "value": "[]"}]},
            {"id": kubernetes.id, "name": "kubernetes", "kwargs": [{"key": "kubernetes_instances", "value": "kept"}]},
        ],
        skill_packages=[{"name": "RCA", "required_tools": ["kubernetes_data_collection", "kubernetes"]}],
    )
    SkillPackage.objects.create(
        package_id="k8s-collection-pack",
        version="1.0.0",
        name="K8s",
        description="",
        team=[1],
        domain="domain.com",
        required_tools=["kubernetes_data_collection"],
        manifest={"required_tools": ["kubernetes_data_collection"]},
    )

    retire_kubernetes_data_collection()

    skill.refresh_from_db()
    assert skill.tools == [{"id": kubernetes.id, "name": "kubernetes", "kwargs": [{"key": "kubernetes_instances", "value": "kept"}]}]
    assert skill.skill_packages[0]["required_tools"] == ["kubernetes"]
    package = SkillPackage.objects.get(package_id="k8s-collection-pack")
    assert package.required_tools == ["kubernetes"]
    assert package.manifest["required_tools"] == ["kubernetes"]
    assert not SkillTools.objects.filter(name="kubernetes_data_collection").exists()


def test_command_renames_collection_tool_when_kubernetes_row_is_absent():
    collection = SkillTools.objects.create(
        name="kubernetes_data_collection",
        description="旧数据采集卡片",
        is_build_in=True,
        team=[1],
        params={"url": "langchain:kubernetes_data_collection", "name": "kubernetes_data_collection", "kwargs": []},
    )
    skill = LLMSkill.objects.create(
        name="collector-only",
        team=[1],
        usage_team=[1],
        tools=[{"id": collection.id, "name": "kubernetes_data_collection", "kwargs": [{"key": "kubernetes_instances", "value": "kept"}]}],
    )

    retire_kubernetes_data_collection()

    skill.refresh_from_db()
    renamed = SkillTools.objects.get(pk=collection.id)
    assert renamed.name == "kubernetes"
    assert renamed.params["url"] == "langchain:kubernetes"
    assert skill.tools == [{"id": collection.id, "name": "kubernetes", "kwargs": [{"key": "kubernetes_instances", "value": "kept"}]}]


def test_sync_removes_catalog_hidden_builtin_tool():
    SkillTools.objects.create(
        name="wiki_material",
        description="对话写入",
        is_build_in=True,
        team=[1],
        params={"url": "langchain:wiki_material", "name": "wiki_material", "kwargs": []},
    )
    assert SkillTools.objects.filter(name="wiki_material").exists()
    assert SkillToolsViewSet().get_queryset().filter(name="wiki_material").exists() is False

    visible_name = f"visible-{uuid.uuid4().hex[:8]}"
    Command().save_to_database([{"id": visible_name, "name": visible_name, "description": "可见", "tools": [], "params": {}}])

    assert not SkillTools.objects.filter(name="wiki_material", is_build_in=True).exists()
    assert SkillTools.objects.filter(name=visible_name, is_build_in=True).exists()
    assert "wiki_material" in ToolsLoader.CATALOG_HIDDEN_TOOL_NAMES


def test_handle_writes_tools_and_raises_on_loader_failure():
    toolkit_id = f"k8s-{uuid.uuid4().hex[:8]}"
    metadata = [{"name": toolkit_id, "description": "k", "tools": [], "constructor_parameters": []}]
    with patch("apps.opspilot.management.commands.parse_tools_yml.ToolsLoader.get_all_tools_metadata", return_value=metadata):
        call_command("parse_tools_yml")
    assert SkillTools.objects.filter(name=toolkit_id, is_build_in=True).exists()

    with patch(
        "apps.opspilot.management.commands.parse_tools_yml.ToolsLoader.get_all_tools_metadata",
        side_effect=RuntimeError("discover failed"),
    ):
        with pytest.raises(CommandError, match="同步失败"):
            call_command("parse_tools_yml")
