import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import yaml
from django.db.models import Case, Q, When
from django.http import HttpResponse, JsonResponse
from django_filters import filters
from django_filters.rest_framework import FilterSet
from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.core.mixinx import EncryptMixin
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.platform_scope import bypasses_write_guard, has_unrestricted_org_scope
from apps.core.utils.ssrf_validator import SSRFError, SSRFValidator
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.viewset_utils import AuthViewSet, LanguageViewSet, team_access_denied_message, user_group_id_set
from apps.opspilot.metis.llm.common.llm_client_factory import DEFAULT_CHAT_TEMPERATURE
from apps.opspilot.metis.llm.tools.elasticsearch.connection import normalize_es_instance, test_es_instance
from apps.opspilot.metis.llm.tools.jenkins.connection import normalize_jenkins_instance, test_jenkins_instance
from apps.opspilot.metis.llm.tools.kubernetes.connection import (
    build_kubernetes_config_from_instance,
    normalize_kubernetes_instance,
    test_kubernetes_instance,
)
from apps.opspilot.metis.llm.tools.mysql.connection import normalize_mysql_instance, test_mysql_instance
from apps.opspilot.metis.llm.tools.oracle.connection import normalize_oracle_instance, test_oracle_instance
from apps.opspilot.metis.llm.tools.postgres.connection import normalize_postgres_instance, test_postgres_instance
from apps.opspilot.metis.llm.tools.redis.connection import normalize_redis_instance, test_redis_instance
from apps.opspilot.metis.llm.tools.resident_builtins import picker_hidden_catalog_names
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
from apps.opspilot.models import LLMModel, LLMSkill, SkillPackage, SkillRequestLog, SkillTools, UserPin
from apps.opspilot.serializers.llm_serializer import (
    LLMModelSerializer,
    LLMSerializer,
    LLMSkillDetailSerializer,
    SkillPackageSerializer,
    SkillRequestLogSerializer,
    SkillTemplateSerializer,
    SkillToolsSerializer,
)
from apps.opspilot.serializers.request_serializers import read_chat_choice_options
from apps.opspilot.services.agent_transfer import (
    AgentArchiveError,
    build_agent_zip,
    import_agent_recipe,
    missing_builtin_message,
    permission_denied_message,
    read_agent_zip,
    read_bounded_upload,
)
from apps.opspilot.services.asset_tags import apply_fallback_tool_tags
from apps.opspilot.services.builtin_tools import (
    BUILTIN_ACTIVEDIRECTORY_TOOL_NAME,
    BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
    BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME,
    BUILTIN_MLOPS_TOOL_NAME,
    BUILTIN_MSSQL_TOOL_NAME,
    BUILTIN_MYSQL_TOOL_NAME,
    BUILTIN_OPENAPI_HTTP_TOOL_NAME,
    BUILTIN_ORACLE_TOOL_NAME,
    BUILTIN_REDIS_TOOL_NAME,
    build_builtin_activedirectory_tool,
    build_builtin_attachment_file_tool,
    build_builtin_conversation_skill_package_tool,
    build_builtin_mlops_tool,
    build_builtin_mssql_tool,
    build_builtin_mysql_tool,
    build_builtin_openapi_http_tool,
    build_builtin_oracle_tool,
    build_builtin_redis_tool,
)
from apps.opspilot.services.caller_identity import CALLER_IDENTITY_CONFIG_KEY, CallerIdentityError, capture_caller_identity
from apps.opspilot.services.chat_attachment_service import ChatAttachmentError, apply_current_turn_attachments
from apps.opspilot.services.conversation_skill_package import AUTHORING_EXTRA_KEY, ENTRY_SKILL_TEST, authoring_context
from apps.opspilot.services.llm_context_budget import parse_context_window_tokens
from apps.opspilot.services.mcp_client import MCPClient
from apps.opspilot.services.skill_channel_chat_service import saas_external_user_id
from apps.opspilot.services.skill_channel_service import sync_skill_channel_usage_teams
from apps.opspilot.services.skill_channel_tool_organization import discard_client_tool_actor
from apps.opspilot.services.skill_memory_service import (
    SkillMemoryConfigError,
    normalize_memory_space_id,
    normalize_write_rounds,
    validate_skill_memory_binding,
)
from apps.opspilot.services.skill_package.importer import DEFAULT_SKILL_PACKAGE_ROOT, SkillPackageImporter
from apps.opspilot.services.skill_package.runtime import build_skill_package_prompt, build_skill_package_strategy, hydrate_skill_packages
from apps.opspilot.services.skill_template_catalog import SkillTemplateCatalogService
from apps.opspilot.services.tool_connection_vault import (
    VaultActor,
    VaultSaveRejected,
    VaultTestRejected,
    open_for_test,
    open_mcp_submission,
    params_claim_vault,
    seal_skill_tools,
    seal_tool_params,
)
from apps.opspilot.services.usage_team import merge_usage_team
from apps.opspilot.services.wiki.chat_material_service import WIKI_MATERIAL_ACTOR_KEY, actor_for_platform_user
from apps.opspilot.utils.agui_chat import stream_agui_chat
from apps.opspilot.utils.mcp_cache import get_cached_mcp_tools, set_cached_mcp_tools
from apps.opspilot.utils.pin_mixin import PinMixin
from apps.opspilot.utils.prompt_utils import merge_skill_params
from apps.opspilot.utils.skill_execution_params import resolve_request_tools
from apps.opspilot.utils.skill_package_params import annotate_packages_missing_params, merge_package_params, validate_package_params
from apps.opspilot.utils.skill_tool_log import log_skill_tools_replaced, skill_tools_before_save
from apps.opspilot.utils.sse_chat import create_error_stream_response, stream_chat
from apps.opspilot.utils.user_message import user_message
from apps.opspilot.utils.vendor_model_mixin import VendorModelMixin
from apps.system_mgmt.utils.network_whitelist_error import build_network_whitelist_error_payload
from apps.system_mgmt.utils.operation_log_utils import log_operation
from config.drf.renderers import CustomRenderer, EventStreamRenderer


class LLMFilter(FilterSet):
    name = filters.CharFilter(field_name="name", lookup_expr="icontains")
    is_template = filters.NumberFilter(field_name="is_template", lookup_expr="exact")
    skill_type = filters.CharFilter(method="filter_skill_type")

    @staticmethod
    def filter_skill_type(qs, field_name, value):
        """查询类型"""
        if not value:
            return qs
        return qs.filter(skill_type__in=[int(i.strip()) for i in value.split(",") if i.strip()])


class LLMViewSet(PinMixin, AuthViewSet):
    pin_content_type = UserPin.CONTENT_TYPE_SKILL
    pin_permission_error_key = "error.permission_update_denied"
    serializer_class = LLMSerializer
    queryset = LLMSkill.objects.all()
    filterset_class = LLMFilter
    permission_key = "skill"

    # F017: 明确允许通过 update 直接写入的标量模型字段白名单。
    # 排除主键 / 审计 / 域 / 内建标记等受保护字段，避免任意 request.data
    # 键被盲目 setattr 到模型上（mass-assignment）。team 等关系字段由下方
    # 专门逻辑处理，不在此列。
    UPDATABLE_SKILL_FIELDS = frozenset(
        {
            "name",
            "llm_model_id",
            "skill_prompt",
            "enable_conversation_history",
            "conversation_window_size",
            "introduction",
            "team",
            "usage_team",
            "show_think",
            "tools",
            "skill_params",
            "skill_packages",
            "skill_package_params",
            "temperature",
            "skill_type",
            "is_template",
            "guide",
            "enable_suggest",
            "enable_query_rewrite",
            "instance_id",
            "skill_id",
            "force_wiki_grounded",
            "allow_wiki_material_write",
            "memory_space_id",
            "memory_write_rounds",
            "run_model_call_limit",
        }
    )

    def get_serializer_class(self):
        if self.action == "retrieve":
            return LLMSkillDetailSerializer
        return super().get_serializer_class()

    def query_by_groups(self, request, queryset):
        """重写排序逻辑：当前用户置顶优先，再按 ID 倒序"""
        return self.query_by_groups_with_pinned(request, queryset)

    @action(methods=["POST"], detail=True)
    @HasPermission("skill_setting-Edit")
    def toggle_pin(self, request, pk=None):
        return super().toggle_pin(request, pk)

    @action(methods=["GET"], detail=False)
    @HasPermission("skill_list-View")
    def get_template_list(self, request):
        skill_list = LLMSkill.objects.filter(is_template=True, is_builtin=True).order_by(
            Case(When(skill_id="builtin:opspilot:ai_assistant", then=0), default=1), "id"
        )
        serializer = SkillTemplateSerializer(skill_list, many=True)
        return Response(serializer.data)

    @HasPermission("skill_list-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("skill_list-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        skill_name = instance.name
        response = super().destroy(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            log_operation(request, "delete", "opspilot", f"删除智能体: {skill_name}")
        return response

    @HasPermission("skill_list-Add")
    def create(self, request, *args, **kwargs):
        params = request.data
        params["team"] = params.get("team", []) or [int(request.COOKIES.get("current_team"))]
        # 校验用户是否有目标组织的权限
        self._validate_org_field_permission(request, params["team"])
        usage_team = params.get("usage_team") or []
        self._validate_org_field_permission(request, [org for org in usage_team if org not in params["team"]])
        params["usage_team"] = merge_usage_team(params["team"], usage_team)
        validate_msg = self._validate_name(params["name"], request.user.group_list, params["team"])
        if validate_msg:
            message = (
                self.loader.get("error.skill_name_exists") if self.loader else f"A skill with the same name already exists in group {validate_msg}."
            )
            if self.loader:
                message = message.format(validate_msg=validate_msg)
            return JsonResponse({"result": False, "message": message})
        if "template_id" in params:
            template_id = params["template_id"]
            if type(template_id) is not int or not 0 < template_id < 2**63:
                return JsonResponse({"result": False, "message": "智能体模板编号无效"}, status=400)
            try:
                params["skill_packages"] = SkillTemplateCatalogService.package_bindings(template_id, request.user.domain)
            except ValueError as exc:
                return JsonResponse({"result": False, "message": str(exc)}, status=400)
        params.setdefault("enable_conversation_history", True)
        supplied_prompt = params.get("skill_prompt")
        if not isinstance(supplied_prompt, str) or not supplied_prompt.strip():
            params["skill_prompt"] = (self.loader.get("skill.default_prompt") if self.loader else None) or (
                "You are a professional assistant. Reply according to these rules:\n"
                "1. For the user's question, retrieve related knowledge from the knowledge base and summarize the answer.\n"
                "2. Based on the user's need, choose and run the appropriate tool.\n"
                "3. Keep the reply accurate. Do not make things up.\n"
                "4. Organize the answer in clear points."
            )
        for item in params.get("skill_params", []):
            if item.get("type") == "password":
                EncryptMixin.encrypt_field("value", item)
        if "skill_package_params" in params:
            try:
                validated = validate_package_params(params.get("skill_package_params"))
                params["skill_package_params"] = merge_package_params(validated, {})
            except ValueError as exc:
                return JsonResponse({"result": False, "message": str(exc)})
        if "tools" in params:
            params["tools"] = ToolsLoader.omit_catalog_hidden_skill_tools(params.get("tools"))
            try:
                params["tools"] = seal_skill_tools(params.get("tools"), [], VaultActor.from_request(request))
            except VaultSaveRejected as exc:
                return JsonResponse({"result": False, "message": str(exc)})
        serializer = self.get_serializer(data=params)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        instance = getattr(serializer, "instance", None)
        if instance is not None and "tools" in params:
            log_skill_tools_replaced(skill_id=instance.id, actor=request.user.username, before=[], after=instance.tools)
        if instance is not None and "skill_package_params" in params:
            instance.skill_package_params = params["skill_package_params"]
            instance.save(update_fields=["skill_package_params"])
        headers = self.get_success_headers(serializer.data)
        response = Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)
        skill_name = response.data.get("name") if isinstance(response.data, dict) else None
        if not skill_name:
            skill_name = request.data.get("name", "")
        log_operation(request, "create", "opspilot", f"新增智能体: {skill_name}")
        return response

    @staticmethod
    def _normalize_skill_param_passwords(params, instance: LLMSkill) -> None:
        old_skill_params = {p.get("key"): p for p in (instance.skill_params or [])}
        for item in params.get("skill_params", []):
            if item.get("type") != "password":
                continue
            if item.get("value") == "******":
                old_param = old_skill_params.get(item.get("key"))
                if old_param:
                    item["value"] = old_param["value"]
            else:
                EncryptMixin.encrypt_field("value", item)

    @staticmethod
    def _normalize_skill_package_params_for_update(request, params, instance: LLMSkill):
        """校验并合并 skill_package_params；失败返回 JsonResponse，成功返回 None。"""
        if "skill_package_params" not in params:
            return None
        try:
            validated = validate_package_params(params.get("skill_package_params"))
            params["skill_package_params"] = merge_package_params(validated, instance.skill_package_params or {})
        except ValueError as exc:
            return JsonResponse({"result": False, "message": str(exc)})
        param_names = []
        for items in (params.get("skill_package_params") or {}).values():
            for item in items or []:
                if isinstance(item, dict) and item.get("key"):
                    param_names.append(str(item["key"]))
        if param_names:
            log_operation(request, "update", "opspilot", f"编辑智能体技能包参数: {instance.name} 变量: {','.join(param_names)}")
        return None

    @staticmethod
    def _normalize_memory_settings(params, user):
        if "memory_space" in params or "memory_space_id" in params:
            raw_space = params.pop("memory_space", None)
            if "memory_space_id" in params:
                raw_space = params.pop("memory_space_id")
            space_id = normalize_memory_space_id(raw_space)
            validate_skill_memory_binding(space_id, user)
            params["memory_space_id"] = space_id
        if "memory_write_rounds" in params:
            params["memory_write_rounds"] = normalize_write_rounds(params.get("memory_write_rounds"))

    def _normalize_run_model_call_limit(self, params):
        """校验每步调用次数；失败返回 JsonResponse，成功返回 None。"""
        if "run_model_call_limit" not in params:
            return None
        try:
            run_model_call_limit = int(params.get("run_model_call_limit"))
        except (TypeError, ValueError):
            run_model_call_limit = 0
        if not 1 <= run_model_call_limit <= 100:
            message = self.loader.get("error.run_model_call_limit_range") if self.loader else "每步调用次数须在 1 到 100 之间"
            return JsonResponse({"result": False, "message": message or "每步调用次数须在 1 到 100 之间"})
        params["run_model_call_limit"] = run_model_call_limit
        return None

    @HasPermission("skill_setting-Edit")
    def update(self, request, *args, **kwargs):  # noqa: C901
        instance: LLMSkill = self.get_object()
        if not request.user.is_superuser:
            current_team = request.COOKIES.get("current_team", "0")
            include_children = request.COOKIES.get("include_children", "0") == "1"
            has_permission = self.get_has_permission(request.user, instance, current_team, include_children=include_children)
            if not has_permission:
                return JsonResponse(
                    {
                        "result": False,
                        "message": (
                            self.loader.get("error.permission_update_denied") if self.loader else "You do not have permission to update this instance"
                        ),
                    }
                )

        params = request.data
        validate_msg = self._validate_name(
            params["name"],
            request.user.group_list,
            params["team"],
            exclude_id=instance.id,
        )
        if validate_msg:
            message = (
                self.loader.get("error.skill_name_exists_update")
                if self.loader
                else f"A skill with the same name already exists in group {validate_msg}."
            )
            if self.loader:
                message = message.format(validate_msg=validate_msg)
            return JsonResponse({"result": False, "message": message})
        if "team" in params:
            delete_team = [i for i in instance.team if i not in params["team"]]
            self.delete_rules(instance.id, delete_team)
            self._validate_org_field_permission(request, [org for org in params["team"] if org not in instance.team])
        if "usage_team" in params:
            extra_orgs = [org for org in (params["usage_team"] or []) if org not in (params.get("team") or instance.team)]
            self._validate_org_field_permission(request, extra_orgs)
        if "llm_model" in params:
            params["llm_model_id"] = params.pop("llm_model")
        try:
            self._normalize_memory_settings(params, request.user)
        except SkillMemoryConfigError as exc:
            return JsonResponse({"result": False, "message": str(exc)})
        limit_error = self._normalize_run_model_call_limit(params)
        if limit_error is not None:
            return limit_error
        if "tools" in params:
            params["tools"] = ToolsLoader.omit_catalog_hidden_skill_tools(params.get("tools"))
            try:
                params["tools"] = seal_skill_tools(params.get("tools"), instance.tools, VaultActor.from_request(request))
            except VaultSaveRejected as exc:
                return JsonResponse({"result": False, "message": str(exc)})
        for tool in params.get("tools", []):
            for i in tool.get("kwargs", []):
                if i.get("type") == "password":
                    EncryptMixin.decrypt_field("value", i)
                    EncryptMixin.encrypt_field("value", i)
        previous_tools = skill_tools_before_save(params, instance.tools)
        self._normalize_skill_param_passwords(params, instance)
        package_params_error = self._normalize_skill_package_params_for_update(request, params, instance)
        if package_params_error is not None:
            return package_params_error
        # F017: 仅允许写入显式白名单内的字段，杜绝把任意 request.data 键
        # 盲目 setattr 到模型（mass-assignment）。受保护字段（id/created_by/
        # domain/is_builtin 等）即便随请求传入也被忽略。
        update_fields = set(self.UPDATABLE_SKILL_FIELDS.intersection(params))
        for key in update_fields:
            setattr(instance, key, params[key])
        # 使用组织不变式：显式传 usage_team，或仅改 team 时重新并入。
        if "usage_team" in params or "team" in params:
            instance.usage_team = merge_usage_team(instance.team, instance.usage_team)
            update_fields.add("usage_team")
        if not instance.instance_id:
            update_fields.add("instance_id")  # LLMSkill.save initializes legacy rows.
        instance.updated_by = request.user.username
        update_fields.add("updated_by")
        instance.save(update_fields=update_fields)
        log_skill_tools_replaced(
            skill_id=instance.id,
            actor=request.user.username,
            before=previous_tools,
            after=instance.tools,
        )
        sync_skill_channel_usage_teams(instance)
        # wiki_knowledge_bases 是 ManyToMany,Django 禁止直接 setattr 赋值,需在保存后用 set() 持久化关联。
        # 否则智能体选择的 Wiki 知识库不会入库(保存后刷新即丢失)。
        if "wiki_knowledge_bases" in params:
            instance.wiki_knowledge_bases.set(params.get("wiki_knowledge_bases") or [])
        log_operation(request, "update", "opspilot", f"编辑智能体: {instance.name}")
        return JsonResponse({"result": True})

    @HasPermission("skill_setting-Edit")
    @action(methods=["POST"], detail=True)
    def authorize_usage_team(self, request, pk=None):
        """授权使用组织：与 Bot.authorize_usage_team 对齐；变更后同步到所有渠道组副本。"""
        obj: LLMSkill = self.get_object()
        if not request.user.is_superuser:
            current_team = self._validate_current_team_permission(request)
            include_children = request.COOKIES.get("include_children", "0") == "1"
            has_permission = self.get_has_permission(request.user, obj, current_team, include_children=include_children)
            if not has_permission:
                msg = self.loader.get("error.permission_update_denied") if self.loader else "You do not have permission to update this instance"
                return JsonResponse({"result": False, "message": msg})
        requested = request.data.get("usage_team", []) or []
        extra_orgs = [org for org in requested if org not in obj.team]
        self._validate_org_field_permission(request, extra_orgs)
        obj.usage_team = merge_usage_team(obj.team, requested)
        obj.updated_by = request.user.username
        obj.save(update_fields=["usage_team", "updated_by"])
        sync_skill_channel_usage_teams(obj)
        response = JsonResponse({"result": True, "data": {"usage_team": obj.usage_team}})
        log_operation(request, "update", "opspilot", f"授权使用组织: {obj.name}")
        return response

    @action(methods=["get"], detail=True, url_path="export")
    def export_agent(self, request, pk=None):
        denied = permission_denied_message(request.user, "skill_setting-Edit")
        if denied:
            return JsonResponse({"result": False, "message": denied}, status=403)
        skill = self.get_object()
        if not getattr(request.user, "is_superuser", False):
            try:
                current_team = self._validate_current_team_permission(request)
            except PermissionDenied as exc:
                detail = getattr(exc, "detail", None)
                return JsonResponse({"result": False, "message": str(detail if detail is not None else exc)}, status=403)
            include_children = request.COOKIES.get("include_children", "0") == "1"
            if not self.get_has_permission(request.user, skill, current_team, include_children=include_children):
                message = self.loader.get("error.permission_update_denied") if self.loader else ""
                return JsonResponse(
                    {"result": False, "message": message or "You do not have permission to update this instance"},
                    status=403,
                )
        try:
            payload = build_agent_zip(skill)
        except AgentArchiveError as exc:
            return JsonResponse({"result": False, "message": str(exc)}, status=400)
        logger.info("agent export finished skill_id=%s", skill.id)
        response = HttpResponse(payload, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="agent-{skill.id}.zip"'
        log_operation(request, "export", "opspilot", f"导出智能体: {skill.name}")
        return response

    @action(methods=["post"], detail=False, url_path="import_agent")
    def import_agent(self, request):
        upload = request.FILES.get("file")
        try:
            data = read_bounded_upload(upload)
            recipe = read_agent_zip(data)
        except AgentArchiveError as exc:
            return JsonResponse({"result": False, "message": str(exc)}, status=400)
        if recipe is None:
            return JsonResponse({"result": False, "message": "文件无法识别，导入已取消"}, status=400)
        denied = permission_denied_message(request.user, "skill_list-Add")
        if denied:
            return JsonResponse({"result": False, "message": denied}, status=403)
        if recipe.needs_tool_add:
            denied = permission_denied_message(request.user, "tool_list-Add")
            if denied:
                return JsonResponse({"result": False, "message": denied}, status=403)
        try:
            team_id = self._validate_current_team_permission(request)
        except PermissionDenied:
            return JsonResponse({"result": False, "message": "当前组织无效，导入已取消"}, status=400)
        missing = missing_builtin_message(recipe)
        if missing:
            return JsonResponse({"result": False, "message": missing}, status=400)
        try:
            result = import_agent_recipe(
                recipe,
                team_id=team_id,
                user=request.user,
                name_taken=lambda name: bool(self._validate_name(name, request.user.group_list or [], [team_id])),
            )
        except AgentArchiveError as exc:
            return JsonResponse({"result": False, "message": str(exc)}, status=400)
        except Exception:
            logger.exception("agent import failed")
            return JsonResponse({"result": False, "message": "导入失败"}, status=500)
        logger.info("agent import finished skill_id=%s note_count=%s", result["id"], len(result["notes"]))
        log_operation(request, "create", "opspilot", f"导入智能体: {result['name']}")
        return JsonResponse({"result": True, "data": result})

    def _skill_execution_error(self, skill_id, protocol, error):
        logger.error(
            "event=skill_execution_failed skill_id=%s protocol=%s failed_stage=execute error_type=%s",
            skill_id,
            protocol,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return self.create_error_stream_response(str(error))

    @staticmethod
    def create_error_stream_response(error_message):
        """
        创建错误的流式响应，用于在流式模式下返回错误信息。

        实际实现位于 utils.sse_chat.create_error_stream_response，此处保留
        静态方法仅为兼容既有调用方。
        """

        return create_error_stream_response(error_message)

    @action(methods=["POST"], detail=False)
    @HasPermission("skill_setting-View")
    def execute(self, request):
        """
        {
            "user_message": "你好", # 用户消息
            "llm_model": 1, # 大模型ID
            "skill_prompt": "abc", # Prompt
            "chat_history": "abc", # 对话历史
            "conversation_window_size": 10, # 对话窗口大小
            "show_think": True, # 是否展示think的内容
            "group": 1,
            "skill_name": "test"
        }
        """
        params = request.data
        try:
            read_chat_choice_options(params)
        except ValueError as e:
            return self.create_error_stream_response(str(e))
        discard_client_tool_actor(params)
        params.pop("cluster_attachment_ids", None)
        params["username"] = request.user.username
        params["user_id"] = request.user.id
        try:
            params[CALLER_IDENTITY_CONFIG_KEY] = capture_caller_identity(request, request.user)
        except CallerIdentityError as e:
            return self.create_error_stream_response(str(e))
        try:
            # 获取客户端IP
            skill_obj = LLMSkill.objects.get(id=int(params["skill_id"]))
            if not request.user.is_superuser:
                current_team = request.COOKIES.get("current_team", "0")
                include_children = request.COOKIES.get("include_children", "0") == "1"
                has_permission = self.get_has_permission(
                    request.user,
                    skill_obj,
                    current_team,
                    is_check=True,
                    include_children=include_children,
                )
                if not has_permission:
                    message = (
                        self.loader.get("error.no_agent_update_permission") if self.loader else "You do not have permission to update this agent."
                    )
                    return self.create_error_stream_response(message)

            current_ip = request.META.get("HTTP_X_FORWARDED_FOR")
            if current_ip:
                current_ip = current_ip.split(",")[0].strip()
            else:
                current_ip = request.META.get("REMOTE_ADDR", "")
                # 这里可以添加具体的配额检查逻辑
            params["skill_type"] = skill_obj.skill_type
            params["tools"] = resolve_request_tools(params.get("tools"), skill_obj.tools)
            params["group"] = params["group"] if params.get("group") else skill_obj.team[0]
            params["enable_suggest"] = False
            params["enable_query_rewrite"] = False
            params["show_think"] = False
            params["temperature"] = DEFAULT_CHAT_TEMPERATURE
            params["locale"] = self.loader.default_lang if self.loader else (getattr(request.user, "locale", "en") or "en")
            params["user_timezone"] = getattr(request.user, "timezone", "") or ""
            # 透传技能绑定的 Wiki 知识库,触发 format_chat_server_kwargs 的检索增强;
            # 否则智能体对话不会引用知识库内容,易凭 LLM 自身知识作答(幻觉)。
            params["wiki_kb_ids"] = list(skill_obj.wiki_knowledge_bases.values_list("id", flat=True))
            params["force_wiki_grounded"] = bool(getattr(skill_obj, "force_wiki_grounded", False))
            params[WIKI_MATERIAL_ACTOR_KEY] = actor_for_platform_user(request.user)
            error_message = self._prepare_skill_package_params(params, skill_obj)
            if error_message:
                return self.create_error_stream_response(error_message)
            self._apply_skill_packages_to_params(params, skill_obj)
            # 合并前端传入的 skill_params 和 DB 中的值（处理 ****** 掩码）

            params["skill_params"] = merge_skill_params(params.get("skill_params", []), skill_obj.skill_params or [])
            # 调用stream_chat函数返回流式响应
            return stream_chat(params, skill_obj.name, {}, current_ip, params["user_message"])
        except LLMSkill.DoesNotExist:
            message = self.loader.get("error.skill_not_found_detail") if self.loader else "Skill not found."
            return self.create_error_stream_response(message)
        except Exception as e:
            return self._skill_execution_error(params.get("skill_id"), "chat", e)

    @action(
        methods=["POST"],
        detail=False,
        renderer_classes=[CustomRenderer, EventStreamRenderer],
    )
    @HasPermission("skill_setting-View")
    def execute_agui(self, request):
        """
        AGUI协议的execute接口

        遵循AGUI协议规范，调用metis的/api/agent/invoke_chatbot_workflow_agui接口

        请求参数与execute相同:
        {
            "user_message": "你好",
            "llm_model": 1,
            "skill_prompt": "abc",
            "chat_history": "abc",
            "conversation_window_size": 10,
            "show_think": True,
            "group": 1,
            "skill_name": "test"
        }

        返回AGUI协议格式的流式响应
        """
        return self._execute_agui(request)

    def _execute_agui(self, request, frozen_skill=None):
        params = request.data
        try:
            read_chat_choice_options(params)
        except ValueError as e:
            return self.create_error_stream_response(str(e))
        discard_client_tool_actor(params)
        params.pop("cluster_attachment_ids", None)
        params["username"] = request.user.username
        params["user_id"] = request.user.id
        try:
            params[CALLER_IDENTITY_CONFIG_KEY] = capture_caller_identity(request, request.user)
        except CallerIdentityError as e:
            return self.create_error_stream_response(str(e))
        try:
            skill_obj = frozen_skill or LLMSkill.objects.get(id=int(params["skill_id"]))
            if not request.user.is_superuser:
                current_team = request.COOKIES.get("current_team", "0")
                include_children = request.COOKIES.get("include_children", "0") == "1"
                has_permission = self.get_has_permission(
                    request.user,
                    skill_obj,
                    current_team,
                    is_check=True,
                    include_children=include_children,
                )
                if not has_permission:
                    message = (
                        self.loader.get("error.no_agent_update_permission") if self.loader else "You do not have permission to update this agent."
                    )
                    return self.create_error_stream_response(message)

            current_ip = request.META.get("HTTP_X_FORWARDED_FOR")
            if current_ip:
                current_ip = current_ip.split(",")[0].strip()
            else:
                current_ip = request.META.get("REMOTE_ADDR", "")

            params["skill_type"] = skill_obj.skill_type
            params["tools"] = resolve_request_tools(params.get("tools"), skill_obj.tools)
            params["group"] = params["group"] if params.get("group") else skill_obj.team[0]
            params["enable_suggest"] = False
            params["enable_query_rewrite"] = False
            params["show_think"] = False
            params["temperature"] = DEFAULT_CHAT_TEMPERATURE
            params["locale"] = self.loader.default_lang if self.loader else (getattr(request.user, "locale", "en") or "en")
            params["user_timezone"] = getattr(request.user, "timezone", "") or ""
            params["browser_use_force_task"] = True
            # 同 execute:透传 Wiki 知识库以触发检索增强,避免智能体不查知识库而凭空作答。
            params["wiki_kb_ids"] = list(skill_obj.wiki_knowledge_bases.values_list("id", flat=True))
            params["force_wiki_grounded"] = bool(getattr(skill_obj, "force_wiki_grounded", False))
            params[WIKI_MATERIAL_ACTOR_KEY] = actor_for_platform_user(request.user)
            error_message = self._prepare_skill_package_params(params, skill_obj)
            if error_message:
                return self.create_error_stream_response(error_message)
            self._apply_skill_packages_to_params(params, skill_obj)
            # 合并前端传入的 skill_params 和 DB 中的值（处理 ****** 掩码）

            params["skill_params"] = merge_skill_params(params.get("skill_params", []), skill_obj.skill_params or [])
            from apps.opspilot.services.chat_attachment_service import load_sendable_attachments
            from apps.opspilot.services.python_sandbox.attachments import ATTACHMENT_GRANT_KEY, issue_attachment_grant

            params.pop(ATTACHMENT_GRANT_KEY, None)
            user_reply = params.get("user_message") or ""
            raw_attachment_ids = params.pop("attachment_ids", None)
            if raw_attachment_ids:
                llm_model = LLMModel.objects.filter(id=params.get("llm_model")).first()
                owner_key = saas_external_user_id(request.user)
                team_id = str(get_current_team(request, "0"))
                try:
                    authorized = load_sendable_attachments(raw_attachment_ids, owner_key, team_id)
                    params["user_message"] = apply_current_turn_attachments(
                        params.get("user_message") or "",
                        raw_attachment_ids,
                        owner_key=owner_key,
                        team_id=team_id,
                        llm_model=llm_model,
                    )
                    params["cluster_attachment_ids"] = [item.id for item in authorized]
                    params[ATTACHMENT_GRANT_KEY] = issue_attachment_grant(
                        owner_key=owner_key,
                        team_id=team_id,
                        attachments=authorized,
                    )
                except ChatAttachmentError as exc:
                    return self.create_error_stream_response(exc.message)

            # 调用AGUI协议的流式响应。调试聊天不回填附件消息，历史不回显。
            params["choice_id"] = str(params.get("choice_id") or "")
            params["choice_option"] = str(params.get("choice_option") or "")
            params[AUTHORING_EXTRA_KEY] = authoring_context(request.user, ENTRY_SKILL_TEST)
            return stream_agui_chat(
                params,
                skill_obj.name,
                {},
                current_ip,
                user_reply,
                skill_id=skill_obj.id,
            )
        except LLMSkill.DoesNotExist:
            message = self.loader.get("error.skill_not_found_detail") if self.loader else "Skill not found."
            return self.create_error_stream_response(message)
        except Exception as e:
            return self._skill_execution_error(params.get("skill_id"), "agui", e)

    @staticmethod
    def _tool_names(tools):
        return {tool.get("name") for tool in (tools or []) if isinstance(tool, dict) and tool.get("name")}

    @staticmethod
    def _prepare_skill_package_params(params, skill_obj: LLMSkill) -> str | None:
        """合并测试面板未保存值与库中密文。失败返回错误文案。"""
        stored = getattr(skill_obj, "skill_package_params", None) or {}
        if "skill_package_params" not in params:
            if stored:
                params["skill_package_params_overlay"] = stored
            return None
        try:
            validated = validate_package_params(params.get("skill_package_params"))
            merged = merge_package_params(validated, stored)
        except ValueError as exc:
            return str(exc)
        params["skill_package_params"] = merged
        params["skill_package_params_overlay"] = merged
        return None

    def _apply_skill_packages_to_params(self, params, skill_obj: LLMSkill):
        skill_packages = hydrate_skill_packages(getattr(skill_obj, "skill_packages", []) or [])
        configured = params.get("skill_package_params")
        if configured is None:
            configured = getattr(skill_obj, "skill_package_params", None) or {}
        skill_packages = annotate_packages_missing_params(skill_packages, configured)
        base_prompt = params.get("skill_prompt") or skill_obj.skill_prompt or ""
        skill_prompt, matched_skill_packages = build_skill_package_prompt(
            base_prompt=base_prompt,
            skill_packages=skill_packages,
            user_message=params.get("user_message", ""),
            available_tool_names=self._tool_names(params.get("tools")),
        )
        params["skill_prompt"] = skill_prompt
        params["matched_skill_packages"] = matched_skill_packages
        # 用户显式选中的全集:不受 substring 匹配限制,用于 backend 物化。
        # 解决"用户在设置里选了 N 个包,但用户消息不含描述关键词 → 后端一个都没物化"的丢包问题。
        params["enabled_skill_packages"] = skill_packages
        # 报告门禁只看 matched：避免寒暄轮仅因「包已启用」就打开
        # config_analysis_report / repair_diff_report。物化仍用 enabled 全集。
        params.update(build_skill_package_strategy(matched_skill_packages))


class ObjFilter(FilterSet):
    name = filters.CharFilter(field_name="name", lookup_expr="icontains")
    enabled = filters.CharFilter(method="filter_enabled")
    vendor = filters.NumberFilter(field_name="vendor_id", lookup_expr="exact")

    @staticmethod
    def filter_enabled(qs, field_name, value):
        """查询类型"""
        if not value:
            return qs
        enabled = value == "1"
        if enabled:
            return qs.filter(enabled=True, vendor__enabled=True)
        return qs.filter(enabled=False)

    @action(methods=["POST"], detail=False)
    def fetch_k8s_deployment_yaml(self, request):
        """按 namespace + name 拉真实 k8s deployment YAML(给前端 diff 模态按需用)。

        前端 modal 默认显示文字描述(issue + 修复建议),点"查看实际 deployment"
        才 fetch 一次,减少不必要请求。SSRF 校验复用 _guard_kubeconfig。
        前端传 skill_id,后端按 skill_id → cluster_name 找 kubeconfig,不暴露给前端。
        """
        from kubernetes import client

        namespace = (request.data.get("namespace") or "").strip()
        name = (request.data.get("name") or "").strip()
        cluster_name = (request.data.get("cluster_name") or "").strip()
        skill_id = request.data.get("skill_id")
        if not namespace or not name or not skill_id or not cluster_name:
            return Response(
                {"result": False, "message": "namespace, name, cluster_name, skill_id are required", "code": "40000"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            # 按 skill_id 查 LLMSkill 找匹配的 kubernetes_instances

            skill = LLMSkill.objects.filter(id=skill_id).first()
            if not skill or not skill.tools:
                return Response(
                    {"result": False, "message": "skill not found or no tools", "code": "40400"},
                    status=status.HTTP_404_NOT_FOUND,
                )
            kubeconfig_data = None
            for tool in skill.tools:
                if tool.get("name") != "kubernetes":
                    continue
                for kw in tool.get("kwargs") or []:
                    if kw.get("key") != "kubernetes_instances":
                        continue
                    instances = kw.get("value")
                    if not isinstance(instances, list):
                        try:
                            instances = json.loads(instances)
                        except Exception:
                            continue
                    for inst in instances:
                        if isinstance(inst, dict) and inst.get("name") == cluster_name:
                            kubeconfig_data = inst.get("kubeconfig_data")
                            break
                if kubeconfig_data:
                    break
            if not kubeconfig_data:
                return Response(
                    {"result": False, "message": f"cluster {cluster_name} not found in skill tools", "code": "40400"},
                    status=status.HTTP_404_NOT_FOUND,
                )
            self._guard_kubeconfig(kubeconfig_data)

            instance_cfg = build_kubernetes_config_from_instance({"kubeconfig_data": kubeconfig_data})
            configuration = client.Configuration()
            if instance_cfg.get("verify_ssl") is not None:
                configuration.verify_ssl = instance_cfg["verify_ssl"]
            api_client = client.ApiClient(configuration=configuration)
            apps_v1 = client.AppsV1Api(api_client=api_client)
            dep = apps_v1.read_namespaced_deployment(name, namespace)
            manifest = api_client.sanitize_for_serialization(dep)
            yaml_str = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False)
            return Response(
                {"result": True, "data": {"yaml": yaml_str, "name": name, "namespace": namespace}, "code": "20000"},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.warning(f"fetch_k8s_deployment_yaml failed: {e}")
            return Response(
                {"result": False, "message": str(e), "code": "50000"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class LLMModelViewSet(VendorModelMixin, AuthViewSet):
    serializer_class = LLMModelSerializer
    queryset = LLMModel.objects.all()
    permission_key = "provider.llm_model"
    filterset_class = ObjFilter

    def _validate_llm_model_name(self, name, group_list, org_value, vendor_id, exclude_id=None):
        """验证 LLM 模型名称在同一供应商和团队中的唯一性"""
        try:
            if not name or not isinstance(name, str):
                return ""

            if not isinstance(group_list, list) or not isinstance(org_value, list):
                return ""

            if not vendor_id:
                return ""

            org_field = self.ORGANIZATION_FIELD
            # 添加 vendor_id 过滤条件
            queryset = self.queryset.filter(name=name, vendor_id=vendor_id)
            if exclude_id:
                queryset = queryset.exclude(id=exclude_id)

            team_list = list(queryset.values_list(org_field, flat=True))
            existing_teams = []

            for team_data in team_list:
                if isinstance(team_data, list):
                    existing_teams.extend(team_data)

            team_name_map = {}
            for group in group_list:
                if isinstance(group, dict) and "id" in group and "name" in group:
                    team_name_map[group["id"]] = group["name"]

            for team_id in org_value:
                if team_id in existing_teams:
                    conflict_team_name = team_name_map.get(team_id, f"Team-{team_id}")
                    return conflict_team_name

            return ""

        except Exception:
            logger.exception("Error in _validate_llm_model_name")
            return ""

    @HasPermission("provide_list-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(methods=["POST"], detail=False)
    @HasPermission("provide_list-View")
    def search_by_groups(self, request):
        model_list = LLMModel.objects.all().values_list("name", flat=True)
        return JsonResponse({"result": True, "data": list(model_list)})

    @HasPermission("provide_list-Add")
    def create(self, request, *args, **kwargs):
        params = request.data
        if not params.get("team"):
            message = self.loader.get("error.team_empty") if self.loader else "The team is empty."
            return JsonResponse({"result": False, "message": message})
        # 校验用户是否有目标组织的权限
        self._validate_org_field_permission(request, params["team"])
        validate_msg = self._validate_llm_model_name(
            params["name"],
            request.user.group_list,
            params["team"],
            params.get("vendor"),
        )
        if validate_msg:
            message = (
                self.loader.get("error.llm_model_name_exists")
                if self.loader
                else f"A LLM Model with the same name already exists in group {validate_msg}."
            )
            if self.loader:
                message = message.format(validate_msg=validate_msg)
            return JsonResponse({"result": False, "message": message})
        try:
            context_window_tokens = parse_context_window_tokens(params.get("context_window_tokens"))
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)})
        LLMModel.objects.create(
            name=params["name"],
            vendor_id=params["vendor"],
            model=params["model"],
            enabled=params.get("enabled", True),
            team=params.get("team"),
            label=params.get("label"),
            is_build_in=False,
            is_multimodal=params.get("is_multimodal", True),
            context_window_tokens=context_window_tokens,
        )
        response = JsonResponse({"result": True})
        log_operation(request, "create", "opspilot", f"新增模型: {params['name']}")
        return response

    @HasPermission("provide_list-Setting")
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        params = request.data
        # 更新时使用请求中的 vendor，如果没有则使用实例原有的 vendor
        vendor_id = params.get("vendor") or instance.vendor_id
        validate_msg = self._validate_llm_model_name(
            params["name"],
            request.user.group_list,
            params["team"],
            vendor_id,
            exclude_id=instance.id,
        )
        if validate_msg:
            message = (
                self.loader.get("error.llm_model_name_exists")
                if self.loader
                else f"A LLM Model with the same name already exists in group {validate_msg}."
            )
            if self.loader:
                message = message.format(validate_msg=validate_msg)
            return JsonResponse({"result": False, "message": message})
        response = super().update(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            model_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not model_name:
                model_name = params.get("name", instance.name)
            log_operation(request, "update", "opspilot", f"编辑模型: {model_name}")
        return response

    @HasPermission("provide_list-Delete")
    def destroy(self, request, *args, **kwargs):
        response = super().destroy(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            model_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not model_name:
                model_name = request.data.get("name", "")
            log_operation(request, "delete", "opspilot", f"删除模型: {model_name}")
        return response


class LogFilter(FilterSet):
    skill_id = filters.NumberFilter(field_name="skill_id", lookup_expr="exact")
    current_ip = filters.CharFilter(field_name="current_ip", lookup_expr="icontains")
    start_time = filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    end_time = filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")


class SkillRequestLogViewSet(LanguageViewSet):
    """技能调用日志 ViewSet - 仅暴露 list 接口，验证 skill 的 team 权限"""

    serializer_class = SkillRequestLogSerializer
    queryset = SkillRequestLog.objects.all()
    filterset_class = LogFilter
    ordering = ("-created_at",)
    # 仅允许 GET (list)，禁用其他内置接口
    http_method_names = ["get", "head", "options"]

    @HasPermission("skill_invocation_logs-View")
    def list(self, request, *args, **kwargs):
        skill_id = request.GET.get("skill_id")
        if not skill_id:
            message = self.loader.get("error.skill_not_found") if self.loader else "Skill id not found"
            return JsonResponse({"result": False, "message": message})

        # 验证 skill 存在且用户有权限访问
        skill = LLMSkill.objects.filter(id=skill_id).first()
        if not skill:
            message = self.loader.get("error.skill_not_found") if self.loader else "Skill not found"
            return JsonResponse({"result": False, "message": message})

        # 验证 current_team 权限。模块角色不必属于该组织，但仍只能看当前组织下的技能日志。
        if not request.user.is_superuser:
            current_team = self._parse_current_team_cookie(request)
            if not has_unrestricted_org_scope(request.user, "opspilot"):
                user_group_ids = {g["id"] for g in getattr(request.user, "group_list", [])}
                if current_team not in user_group_ids:
                    raise PermissionDenied(self.loader.get("error.no_permission_access_team") if self.loader else "无权访问该团队数据")
            if current_team not in (skill.team or []):
                raise PermissionDenied(self.loader.get("error.no_permission_access_skill") if self.loader else "无权访问该技能的日志")

        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        """禁用 retrieve 接口"""
        return JsonResponse({"result": False, "message": "接口未启用"}, status=405)


class SkillPackageViewSet(AuthViewSet):
    serializer_class = SkillPackageSerializer
    queryset = SkillPackage.objects.all().order_by("-id")
    permission_key = "tools"

    @staticmethod
    def _cleanup_storage_path(storage_path_text: str) -> bool:
        """删技能包时清掉磁盘 storage_path(物化的 SKILL.md + extracted 资源)。

        Safety:目标路径必须落在 DEFAULT_SKILL_PACKAGE_ROOT 之下,避免 storage_path
        被恶意改成 host 任意路径后误删。失败只 warn 不抛——留个孤儿目录比
        直接拒绝删除友好,管理员可以手动 rmtree。
        """
        if not storage_path_text:
            return False
        try:
            target = Path(storage_path_text).resolve()
            root = DEFAULT_SKILL_PACKAGE_ROOT.resolve()
            if root in target.parents and target.exists():
                shutil.rmtree(target)
                logger.info("[skill-package] 清理磁盘目录: %s", target)
                return True
        except Exception as e:
            logger.warning("[skill-package] 清理磁盘目录失败 %s: %r", storage_path_text, e)
        return False

    def get_queryset_by_permission(self, request, queryset, permission_key=None):
        """技能包按调用者的域可见，不再按分组或工具实例规则过滤。"""
        user = getattr(request, "user", None)
        if not user:
            message = self.loader.get("error.user_not_found") if self.loader else "User not found in request"
            return self.value_error(message)
        if not has_unrestricted_org_scope(user):
            current_team = self._parse_current_team_cookie(request)
            if current_team not in user_group_id_set(user):
                raise PermissionDenied(team_access_denied_message(request, getattr(self, "loader", None)))
        domain = getattr(user, "domain", "") or ""
        return queryset.filter(domain=domain)

    def get_has_permission(self, user, instance, current_team, is_list=False, is_check=False, include_children=False):
        """同一域即可查看和操作。分组不作为技能包的行级边界。"""
        return (getattr(user, "domain", "") or "") == (getattr(instance, "domain", "") or "")

    def _validate_update_access(self, request, instance, data):
        """允许同域其他分组修改标签。不要求当前组属于技能包的分组。"""
        user = getattr(request, "user", None)
        if bypasses_write_guard(user):
            return None
        if getattr(user, "is_auditor", False):
            message = self.loader.get("error.no_permission_update") if self.loader else "User does not have permission to update this instance"
            return self.value_error(message)
        current_team = self._parse_current_team_cookie(request, default=None)
        if current_team is None:
            message = self.loader.get("error.invalid_current_team") if self.loader else "Invalid current_team cookie"
            return self.value_error(message)
        if not has_unrestricted_org_scope(user) and current_team not in user_group_id_set(user):
            raise PermissionDenied(team_access_denied_message(request, getattr(self, "loader", None)))
        if not self.get_has_permission(user, instance, current_team):
            message = self.loader.get("error.no_permission_update") if self.loader else "User does not have permission to update this instance"
            return self.value_error(message)
        return None

    @staticmethod
    def _drop_incoming_team(request):
        data = getattr(request, "data", None)
        if not isinstance(data, dict) or "team" not in data:
            return
        if getattr(data, "_mutable", None) is False:
            data._mutable = True
            data.pop("team", None)
            data._mutable = False
            return
        data.pop("team", None)

    @HasPermission("tool_list-Delete")
    def destroy(self, request, *args, **kwargs):
        """删技能包:DRF 默认 destroy 删 DB 行,再调 _cleanup_storage_path 清磁盘。"""
        instance = self.get_object()
        if getattr(instance, "is_build_in", False):
            return Response(
                {"result": False, "message": user_message(request, "error.builtin_skill_package_not_deletable", "内置技能包不可删除", self.loader)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        storage_path_text = str(getattr(instance, "storage_path", "") or "")
        response = super().destroy(request, *args, **kwargs)
        if not SkillPackage.objects.filter(pk=instance.pk).exists():
            self._cleanup_storage_path(storage_path_text)
        return response

    def get_queryset(self):
        queryset = super().get_queryset()
        user = getattr(getattr(self, "request", None), "user", None)
        if not getattr(user, "is_authenticated", False):
            queryset = queryset.none()
        else:
            queryset = queryset.filter(domain=getattr(user, "domain", "") or "")
        is_enabled = self.request.query_params.get("is_enabled")
        if is_enabled not in (None, ""):
            queryset = queryset.filter(is_enabled=str(is_enabled).lower() in ("1", "true", "yes"))

        keyword = (self.request.query_params.get("search") or "").strip()
        if keyword:
            queryset = queryset.filter(
                Q(name__icontains=keyword) | Q(package_id__icontains=keyword) | Q(description__icontains=keyword) | Q(category__icontains=keyword)
            )
        return queryset

    @HasPermission("tool_list-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("tool_list-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("tool_list-Edit")
    def update(self, request, *args, **kwargs):
        self._drop_incoming_team(request)
        return super().update(request, *args, **kwargs)

    @HasPermission("tool_list-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    def _skill_package_import_message(self, request, exc: ValueError) -> str:
        """导入失败时按页面语言返回文案。导入器仍抛中文原句，这里只翻译返回给页面的句子。"""
        text = str(exc)
        if text == "技能包文件不存在":
            return user_message(request, "error.skill_package_file_missing", text, self.loader)
        missing_prefix = "技能包缺少 "
        if text.startswith(missing_prefix):
            template = user_message(
                request,
                "error.skill_package_missing_file",
                "技能包缺少 {filename}",
                self.loader,
            )
            return template.format(filename=text[len(missing_prefix) :])
        return text

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-Add")
    def import_zip(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return Response(
                {"result": False, "message": user_message(request, "error.skill_package_zip_required", "请上传技能包 ZIP 文件", self.loader)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not upload.name.lower().endswith(".zip"):
            return Response(
                {"result": False, "message": user_message(request, "error.skill_package_must_be_zip", "技能包必须是 ZIP 文件", self.loader)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        temp_path = ""
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as temp_file:
                temp_path = temp_file.name
                for chunk in upload.chunks():
                    temp_file.write(chunk)

            organization_id = str(request.COOKIES.get("current_team") or "default")
            result = SkillPackageImporter().import_zip(temp_path, organization_id=organization_id)
            domain = getattr(request.user, "domain", "domain.com") or "domain.com"
            team = [int(organization_id)] if organization_id.isdigit() else []
            package, created = SkillPackage.objects.update_or_create(
                package_id=result.skill_id,
                version=result.version,
                domain=domain,
                defaults={
                    "name": result.name,
                    "description": result.description,
                    "category": result.category,
                    "source_type": "zip",
                    "storage_path": str(result.storage_path),
                    "manifest": result.manifest,
                    "skill_markdown": result.skill_markdown,
                    "required_tools": result.required_tools,
                    "triggers": result.triggers,
                    "team": team,
                    "updated_by": request.user.username,
                    "updated_by_domain": domain,
                    "is_enabled": True,
                },
            )
            if created:
                package.created_by = request.user.username
                package.domain = domain
                package.save(update_fields=["created_by", "domain"])
            serializer = self.get_serializer(package)
            log_operation(request, "create", "opspilot", f"导入技能包: {package.name}")
            return Response({"result": True, "data": serializer.data})
        except ValueError as exc:
            return Response(
                {"result": False, "message": self._skill_package_import_message(request, exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            logger.exception("Import skill package failed")
            return Response({"result": False, "message": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-Add")
    def import_local(self, request):
        """从本地服务器目录导入技能包。

        适配 Anthropic Agent Skills 风格的本地目录(如从 GitHub 下载的
        ``<repo>/<skill-name>/SKILL.md`` 布局)。
        与 ``import_zip`` 共享同一存储布局,DB 行通过 ``package_id+version+domain``
        去重,多次导入同一包会覆盖。

        请求参数:
          source_dir: 绝对路径,必须在 ``DEFAULT_SKILL_PACKAGE_ROOT`` 之下(防越界)。
        """
        source_dir = (request.data.get("source_dir") or "").strip()
        if not source_dir:
            return Response(
                {"result": False, "message": "请提供技能包目录路径(source_dir)"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            organization_id = str(request.COOKIES.get("current_team") or "default")
            result = SkillPackageImporter().import_local_dir(source_dir, organization_id=organization_id)
            domain = getattr(request.user, "domain", "domain.com") or "domain.com"
            team = [int(organization_id)] if organization_id.isdigit() else []
            package, created = SkillPackage.objects.update_or_create(
                package_id=result.skill_id,
                version=result.version,
                domain=domain,
                defaults={
                    "name": result.name,
                    "description": result.description,
                    "category": result.category,
                    "source_type": "local",
                    "source_url": source_dir,
                    "storage_path": str(result.storage_path),
                    "manifest": result.manifest,
                    "skill_markdown": result.skill_markdown,
                    "required_tools": result.required_tools,
                    "triggers": result.triggers,
                    "team": team,
                    "updated_by": request.user.username,
                    "updated_by_domain": domain,
                    "is_enabled": True,
                },
            )
            if created:
                package.created_by = request.user.username
                package.domain = domain
                package.save(update_fields=["created_by", "domain"])
            serializer = self.get_serializer(package)
            log_operation(request, "create", "opspilot", f"导入技能包(本地): {package.name}")
            return Response({"result": True, "data": serializer.data})
        except ValueError as exc:
            return Response(
                {"result": False, "message": self._skill_package_import_message(request, exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            logger.exception("Import local skill package failed")
            return Response({"result": False, "message": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ToolsFilter(FilterSet):
    display_name = filters.CharFilter(field_name="display_name", lookup_expr="icontains")


class SkillToolsViewSet(AuthViewSet):
    serializer_class = SkillToolsSerializer
    queryset = SkillTools.objects.all().order_by("-id")
    filterset_class = ToolsFilter
    permission_key = "tools"

    def get_queryset_by_permission(self, request, queryset, permission_key=None):
        """MCP 仍按分组过滤。内置工具对各组可见。"""
        result = super().get_queryset_by_permission(request, queryset, permission_key)
        if isinstance(result, JsonResponse):
            return result
        return (result | queryset.filter(is_build_in=True)).distinct()

    def get_has_permission(self, user, instance, current_team, is_list=False, is_check=False, include_children=False):
        if getattr(instance, "is_build_in", False):
            return True
        return super().get_has_permission(user, instance, current_team, is_list, is_check, include_children)

    def _validate_update_access(self, request, instance, data):
        if not getattr(instance, "is_build_in", False):
            return super()._validate_update_access(request, instance, data)
        user = getattr(request, "user", None)
        if bypasses_write_guard(user):
            return None
        if getattr(user, "is_auditor", False):
            message = self.loader.get("error.no_permission_update") if self.loader else "User does not have permission to update this instance"
            return self.value_error(message)
        current_team = self._parse_current_team_cookie(request, default=None)
        if current_team is None:
            message = self.loader.get("error.invalid_current_team") if self.loader else "Invalid current_team cookie"
            return self.value_error(message)
        if not has_unrestricted_org_scope(user) and current_team not in user_group_id_set(user):
            raise PermissionDenied(team_access_denied_message(request, getattr(self, "loader", None)))
        return None

    def get_queryset(self):
        hidden = ToolsLoader.CATALOG_HIDDEN_TOOL_NAMES | picker_hidden_catalog_names()
        return super().get_queryset().exclude(is_build_in=True, name__in=hidden)

    def _ssrf_error_response(self, error):
        """统一 SSRF 拦截响应，并为可通过白名单放行的目标提供稳定契约。"""
        error_code = getattr(error, "code", "CONNECTION_TARGET_FORBIDDEN")
        if error_code == "NETWORK_WHITELIST_REQUIRED":
            return JsonResponse(
                build_network_whitelist_error_payload(self.loader),
                status=status.HTTP_400_BAD_REQUEST,
            )

        message = (
            self.loader.get("error.connection_target_forbidden", "Connection target is not allowed")
            if self.loader
            else "Connection target is not allowed"
        )
        return JsonResponse(
            {"result": False, "code": error_code, "message": message},
            status=status.HTTP_400_BAD_REQUEST,
        )

    @staticmethod
    def _guard_connection_host(host, port=None):
        """对 host(:port) 形式的连接目标做 SSRF 校验。

        复用统一的 ``SSRFValidator``：把 host/port 拼成 http(s) URL 后走与
        fetch/browser 工具同款的私网 / 链路本地 / 回环 / 云元数据阻断逻辑，
        防止被诱导对内网做端口扫描 / SSRF。

        Raises:
            SSRFError: 目标解析到被禁止的地址。
        """
        if host is None or str(host).strip() == "":
            return
        host = str(host).strip()
        # 去除可能误带的协议前缀，仅取主机名用于校验。
        netloc = host
        if "://" in netloc:
            netloc = urlparse(host).hostname or host
        target = f"http://{netloc}"
        if port not in (None, ""):
            target = f"http://{netloc}:{port}"
        SSRFValidator.validate(target)

    @classmethod
    def _guard_connection_url(cls, url):
        """对完整 URL 形式的连接目标做 SSRF 校验。"""
        if not url or not str(url).strip():
            return
        SSRFValidator.validate(str(url).strip())

    @classmethod
    def _guard_kubeconfig(cls, kubeconfig_data):
        """对 kubeconfig 中所有 cluster.server 地址做 SSRF 校验。

        防止通过上传任意 kubeconfig 诱导服务端连接内网 API server。
        非 http(s) 的 server 地址（理论上 k8s 仅用 https）会被校验器拒绝。
        """
        if not kubeconfig_data or not str(kubeconfig_data).strip():
            return

        try:
            kubeconfig = yaml.safe_load(kubeconfig_data)
        except Exception:
            # 无法解析的 kubeconfig 交由后续 normalize/连接逻辑报错，
            # 这里不替它产生误导性的 SSRF 错误。
            return
        if not isinstance(kubeconfig, dict):
            return
        for cluster in kubeconfig.get("clusters", []) or []:
            if not isinstance(cluster, dict):
                continue
            server = (cluster.get("cluster") or {}).get("server")
            if server:
                SSRFValidator.validate(str(server).strip())

    @action(detail=False, methods=["get"], url_path="timeseries_predict_servings")
    @HasPermission("tool_list-View")
    def timeseries_predict_servings(self, request):
        """列出当前组织可选的时序预测服务，供智能体绑定。"""
        # 延迟导入：mlops.nats_api 会拉起时序预测视图，避免 OpsPilot 启动时加载。
        from apps.mlops.nats_api import get_mlops_module_data

        team_id = get_current_team(request)
        if not team_id:
            return Response({"result": False, "message": "当前组织不能为空"}, status=status.HTTP_400_BAD_REQUEST)
        actor_context = {
            "is_superuser": bool(getattr(request.user, "is_superuser", False)),
            "group_list": getattr(request.user, "group_list", None) or [],
            "locale": getattr(request.user, "locale", None) or "zh-Hans",
        }
        result = get_mlops_module_data(
            "serving",
            "timeseries_predict_serving",
            1,
            500,
            team_id,
            actor_context=actor_context,
            predictable_only=True,
        )
        return Response(result)

    @action(detail=False, methods=["get"], url_path="log_clustering_servings")
    @HasPermission("tool_list-View")
    def log_clustering_servings(self, request):
        """列出当前组织可选的日志聚类发布记录，供智能体绑定。"""
        # 延迟导入：mlops.nats_api 会拉起预测视图，避免 OpsPilot 启动时加载。
        from apps.mlops.nats_api import get_mlops_module_data

        team_id = get_current_team(request)
        if not team_id:
            return Response({"result": False, "message": "当前组织不能为空"}, status=status.HTTP_400_BAD_REQUEST)
        actor_context = {
            "is_superuser": bool(getattr(request.user, "is_superuser", False)),
            "group_list": getattr(request.user, "group_list", None) or [],
            "locale": getattr(request.user, "locale", None) or "zh-Hans",
        }
        result = get_mlops_module_data(
            "serving",
            "log_clustering_serving",
            1,
            500,
            team_id,
            actor_context=actor_context,
            predictable_only=True,
        )
        return Response(result)

    @HasPermission("tool_list-View")
    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        if isinstance(response.data, list):
            loader = LanguageLoader(app="opspilot", default_lang=getattr(request.user, "locale", "en") or "en")
            if not any(item.get("name") == BUILTIN_ATTACHMENT_FILE_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_attachment_file_tool(loader))
            if not any(item.get("name") == BUILTIN_OPENAPI_HTTP_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_openapi_http_tool(loader))
            if not any(item.get("name") == BUILTIN_REDIS_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_redis_tool(loader))
            if not any(item.get("name") == BUILTIN_MYSQL_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_mysql_tool(loader))
            if not any(item.get("name") == BUILTIN_ORACLE_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_oracle_tool(loader))
            if not any(item.get("name") == BUILTIN_MSSQL_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_mssql_tool(loader))
            if not any(item.get("name") == BUILTIN_ACTIVEDIRECTORY_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_activedirectory_tool(loader))
            if not any(item.get("name") == BUILTIN_MLOPS_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_mlops_tool(loader))
            if not any(item.get("name") == BUILTIN_CONVERSATION_SKILL_PACKAGE_TOOL_NAME for item in response.data):
                response.data.append(build_builtin_conversation_skill_package_tool(loader))
            for item in response.data:
                if isinstance(item, dict) and isinstance(item.get("id"), int) and item["id"] < 0:
                    apply_fallback_tool_tags(item)
        return response

    def _seal_tool_params_request(self, request):
        data = request.data
        if not isinstance(data, dict) or not isinstance(data.get("params"), dict):
            return None
        try:
            data["params"] = seal_tool_params(data["params"], VaultActor.from_request(request))
        except VaultSaveRejected as exc:
            return JsonResponse({"result": False, "message": str(exc)})
        return None

    @HasPermission("tool_list-Add")
    def create(self, request, *args, **kwargs):
        rejected = self._seal_tool_params_request(request)
        if rejected is not None:
            return rejected
        response = super().create(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            tool_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not tool_name:
                tool_name = request.data.get("name", "")
            log_operation(request, "create", "opspilot", f"新增工具: {tool_name}")
        return response

    @HasPermission("tool_list-Setting")
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        if not getattr(instance, "is_build_in", False):
            rejected = self._seal_tool_params_request(request)
            if rejected is not None:
                return rejected
        response = super().update(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            tool_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not tool_name:
                tool_name = request.data.get("name", "")
            log_operation(request, "update", "opspilot", f"编辑工具: {tool_name}")
        return response

    @HasPermission("tool_list-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if getattr(instance, "is_build_in", False):
            return Response(
                {"result": False, "message": user_message(request, "error.builtin_tool_not_deletable", "内置工具不可删除", self.loader)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        response = super().destroy(request, *args, **kwargs)
        if SkillTools.objects.filter(pk=instance.pk).exists():
            return response
        tool_name = response.data.get("name") if isinstance(response.data, dict) else None
        if not tool_name:
            tool_name = request.data.get("name", "")
        log_operation(request, "delete", "opspilot", f"删除工具: {tool_name}")
        return response

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def get_mcp_tools(self, request):
        """
        根据 MCP server 地址获取子工具列表

        MCP (Model Context Protocol) 标准握手流程:
        1. initialize - 建立连接并获取 session ID
        2. notifications/initialized - 通知服务器初始化完成
        3. tools/list - 请求工具列表

        请求参数:
            server_url: MCP server 地址
            enable_auth: 是否启用基本认证
            auth_token: 基本认证的 token
            force_refresh: 是否强制刷新缓存（可选，默认 False）
        返回格式:
            {
                "result": True,
                "data": [
                    {
                        "name": "tool_name",
                        "description": "tool description",
                        "input_schema": {...}
                    }
                ],
                "cached": True/False  # 是否来自缓存
            }
        """
        server_url = request.data.get("server_url")
        transport = request.data.get("transport", "")
        enable_auth = request.data.get("enable_auth", False)
        auth_token = request.data.get("auth_token", "")
        force_refresh = request.data.get("force_refresh", False)

        if not server_url:
            message = self.loader.get("error.server_url_required") if self.loader else "MCP server URL is required"
            return JsonResponse({"result": False, "message": message})

        # SSRF 防护：复用统一校验器（与 fetch/browser 工具同款），阻断私网 /
        # 链路本地 / 回环 / 云元数据地址以及非 http(s) 协议，避免服务端被诱导
        # 访问内网 MCP 服务。
        try:
            SSRFValidator.validate(server_url)
        except SSRFError as error:
            logger.warning("Blocked MCP server URL by SSRF guard: server_url=%s, reason=%s", server_url, error)
            message = self.loader.get("error.mcp_server_url_forbidden") if self.loader else "MCP server URL is not allowed"
            return JsonResponse({"result": False, "message": f"{message}: {error}"})

        if isinstance(request.data, dict) and params_claim_vault(request.data):
            try:
                _opened, vault_token = open_mcp_submission(request.data, VaultActor.from_request(request))
            except VaultTestRejected as exc:
                return JsonResponse({"result": False, "message": str(exc)})
            if vault_token is not None:
                auth_token = vault_token
                enable_auth = True

        # 先查缓存（非强制刷新时）
        if not force_refresh:
            cached_tools = get_cached_mcp_tools(server_url, auth_token, transport)
            if cached_tools is not None:
                return JsonResponse({"result": True, "data": cached_tools, "cached": True})

        # 构建 MCP 客户端配置
        mcp_config = {"server_url": server_url, "transport": transport}

        # 如果启用认证，添加认证信息
        if enable_auth:
            if not auth_token:
                message = self.loader.get("error.auth_token_required") if self.loader else "Auth token is required when authentication is enabled"
                return JsonResponse({"result": False, "message": message})

            mcp_config["enable_auth"] = True
            mcp_config["auth_token"] = auth_token

        try:
            with MCPClient(**mcp_config) as mcp_client:
                tools = mcp_client.get_tools()
                # 缓存结果
                set_cached_mcp_tools(server_url, tools, auth_token, transport)
                return JsonResponse({"result": True, "data": tools, "cached": False})
        except Exception as e:
            logger.exception("Failed to fetch MCP tools: server_url=%s", server_url)
            message = self.loader.get("error.mcp_server_error") if self.loader else "Error occurred while fetching MCP tools"
            return JsonResponse({"result": False, "message": f"{message}: {str(e)}"})

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_redis_connection(self, request):
        try:
            self._guard_connection_url(request.data.get("url"))
            if not request.data.get("url"):
                self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("redis", request.data, VaultActor.from_request(request))
            instance = normalize_redis_instance(opened)
            if test_redis_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except RedisError as error:
            return JsonResponse({"result": False, "message": f"Redis connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        except TypeError as error:
            return JsonResponse({"result": False, "message": f"Redis connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Redis connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_mysql_connection(self, request):
        try:
            self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("mysql", request.data, VaultActor.from_request(request))
            instance = normalize_mysql_instance(opened)
            if test_mysql_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"MySQL connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "MySQL connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_oracle_connection(self, request):
        try:
            self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("oracle", request.data, VaultActor.from_request(request))
            instance = normalize_oracle_instance(opened)
            if test_oracle_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"Oracle connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Oracle connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_mssql_connection(self, request):
        from apps.opspilot.metis.llm.tools.mssql.connection import normalize_mssql_instance, test_mssql_instance

        try:
            self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("mssql", request.data, VaultActor.from_request(request))
            instance = normalize_mssql_instance(opened)
            if test_mssql_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"MSSQL connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "MSSQL connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_postgres_connection(self, request):
        try:
            self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("postgres", request.data, VaultActor.from_request(request))
            instance = normalize_postgres_instance(opened)
            if test_postgres_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"PostgreSQL connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "PostgreSQL connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_es_connection(self, request):
        try:
            self._guard_connection_url(request.data.get("url"))
            opened = open_for_test("elasticsearch", request.data, VaultActor.from_request(request))
            instance = normalize_es_instance(opened)
            if test_es_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"Elasticsearch connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Elasticsearch connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_jenkins_connection(self, request):
        try:
            self._guard_connection_url(request.data.get("jenkins_url"))
            opened = open_for_test("jenkins", request.data, VaultActor.from_request(request))
            instance = normalize_jenkins_instance(opened)
            if test_jenkins_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"Jenkins connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Jenkins connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_kubernetes_connection(self, request):
        try:
            self._guard_kubeconfig(request.data.get("kubeconfig_data"))
            opened = open_for_test("kubernetes", request.data, VaultActor.from_request(request))
            self._guard_kubeconfig(opened.get("kubeconfig_data"))
            instance = normalize_kubernetes_instance(opened)
            if test_kubernetes_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"Kubernetes connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Kubernetes connection test failed"}, status=status.HTTP_400_BAD_REQUEST)

    @action(methods=["POST"], detail=False)
    @HasPermission("tool_list-View")
    def test_ad_connection(self, request):
        from apps.opspilot.metis.llm.tools.activedirectory.connection import normalize_ad_instance, test_ad_instance

        try:
            self._guard_connection_host(request.data.get("host"), request.data.get("port"))
            opened = open_for_test("activedirectory", request.data, VaultActor.from_request(request))
            instance = normalize_ad_instance(opened)
            if test_ad_instance(instance):
                return JsonResponse({"result": True, "data": {"success": True}})
        except SSRFError as error:
            return self._ssrf_error_response(error)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as error:
            return JsonResponse({"result": False, "message": f"Active Directory connection test failed: {error}"}, status=status.HTTP_400_BAD_REQUEST)
        return JsonResponse({"result": False, "message": "Active Directory connection test failed"}, status=status.HTTP_400_BAD_REQUEST)
