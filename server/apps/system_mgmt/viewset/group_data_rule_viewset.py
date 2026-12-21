from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django_filters import filters
from django_filters.rest_framework import FilterSet
from rest_framework.decorators import action

from apps.core.decorators.api_permission import HasPermission
from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.module_scope import client_id_from_request
from apps.core.utils.permission_cache import clear_users_permission_cache
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.user_group import normalize_user_group_ids
from apps.core.utils.viewset_utils import LanguageViewSet
from apps.rpc.alerts import Alerts
from apps.rpc.apm import Apm
from apps.rpc.cmdb import CMDB
from apps.rpc.job_mgmt import JobMgmt
from apps.rpc.log import Log
from apps.rpc.mlops import MLOps
from apps.rpc.monitor import Monitor
from apps.rpc.node_mgmt import NodeMgmt
from apps.rpc.operation_analysis import OperationAnalysisRPC
from apps.rpc.opspilot import OpsPilot
from apps.rpc.patch_mgmt import PatchMgmt
from apps.rpc.rum import Rum
from apps.rpc.system_mgmt import SystemMgmt
from apps.rpc.workflow import WorkflowMgmt
from apps.system_mgmt.models import GroupDataRule, UserRule
from apps.system_mgmt.serializers import GroupDataRuleSerializer
from apps.system_mgmt.services.data_rule_grants import copy_rule, fill_unadded_types
from apps.system_mgmt.utils.group_filter_mixin import get_user_group_ids
from apps.system_mgmt.utils.operation_log_utils import log_operation


def _build_actor_context(request, loader=None):
    loader = loader or LanguageLoader(app="system_mgmt", default_lang=getattr(getattr(request, "user", None), "locale", "en") or "en")
    current_team = get_current_team(request)
    if current_team in (None, ""):
        message = loader.get("error.current_team_required")
        return None, JsonResponse({"result": False, "message": message}, status=400)

    try:
        current_team = int(current_team)
    except (TypeError, ValueError):
        message = loader.get("error.invalid_current_team")
        return None, JsonResponse({"result": False, "message": message}, status=400)

    return {
        "username": request.user.username,
        "domain": request.user.domain,
        "current_team": current_team,
        "app": client_id_from_request(request),
        "include_children": request.COOKIES.get("include_children", "0") == "1",
        "is_superuser": request.user.is_superuser,
        "group_list": normalize_user_group_ids(getattr(request.user, "group_list", [])),
    }, None


class GroupDataRuleFilter(FilterSet):
    name = filters.CharFilter(field_name="name", lookup_expr="icontains")
    group_id = filters.CharFilter(field_name="group_id", lookup_expr="exact")
    app = filters.CharFilter(field_name="app", lookup_expr="exact")


class GroupDataRuleViewSet(LanguageViewSet):
    """数据权限规则 ViewSet - 禁用未使用的 retrieve/partial_update 接口

    权限校验：
    - 所有接口需要对应的 HasPermission 装饰器
    - list 限制为用户有权限的组的规则
    - create/update/destroy 校验 group_id 属于用户有权限的组
    """

    queryset = GroupDataRule.objects.all().order_by("-id")
    serializer_class = GroupDataRuleSerializer
    filterset_class = GroupDataRuleFilter
    # 仅允许 GET (list, actions), POST (create), PUT (update), DELETE (destroy)
    # 禁用 PATCH (partial_update)
    http_method_names = ["get", "post", "put", "delete", "options"]

    def _loader(self, request):
        return getattr(self, "loader", None) or LanguageLoader(
            app="system_mgmt", default_lang=getattr(getattr(request, "user", None), "locale", "en") or "en"
        )

    def _get_user_group_ids(self, user):
        """获取用户有权限的组ID集合"""
        return get_user_group_ids(user)

    def _validate_group_permission(self, request, group_id):
        """校验用户是否有权限访问指定组

        Args:
            request: 请求对象
            group_id: 要校验的组ID

        Returns:
            tuple: (is_valid, error_response)
        """
        if getattr(request.user, "is_superuser", False):
            return True, None

        user_group_ids = self._get_user_group_ids(request.user)
        if group_id not in user_group_ids:
            message = self._loader(request).get("error.no_permission_access_group")
            return False, JsonResponse({"result": False, "message": message}, status=403)
        return True, None

    def _filter_by_accessible_groups(self, queryset, user):
        """按用户有权限的组筛选规则

        Args:
            queryset: 原始查询集
            user: 当前用户对象

        Returns:
            QuerySet: 筛选后的查询集
        """
        if getattr(user, "is_superuser", False):
            return queryset

        user_group_ids = self._get_user_group_ids(user)
        if not user_group_ids:
            return queryset.none()

        # 筛选 group_id 在用户有权限的组中的规则
        return queryset.filter(group_id__in=user_group_ids)

    def retrieve(self, request, *args, **kwargs):
        """禁用内置 retrieve 接口"""
        return JsonResponse({"result": False, "message": self._loader(request).get("error.api_not_enabled")}, status=405)

    @HasPermission("data_permission-Delete")
    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()

        # 校验用户是否有权限访问该规则所属的组
        is_valid, error_response = self._validate_group_permission(request, obj.group_id)
        if not is_valid:
            return error_response

        rule_name = obj.name
        rule_id = obj.id

        # 获取绑定到此规则的用户，在删除前获取
        affected_users = list(UserRule.objects.filter(group_rule_id=rule_id).values("username", "domain"))

        with transaction.atomic():
            response = super().destroy(request, *args, **kwargs)
            if response.status_code == 204 and affected_users:
                clear_users_permission_cache(affected_users)

        # 记录操作日志
        if response.status_code == 204:
            log_operation(
                request,
                "delete",
                "system-manager",
                f"删除数据权限: {rule_name}",
                target_type="group_data_rule",
                target_id=rule_id,
                target_name=rule_name,
                outcome="success",
            )

        return response

    @HasPermission("data_permission-Add")
    def create(self, request, *args, **kwargs):
        # 校验用户是否有权限访问该规则所属的组
        group_id = request.data.get("group_id")
        if group_id:
            is_valid, error_response = self._validate_group_permission(request, int(group_id))
            if not is_valid:
                return error_response

        response = super().create(request, *args, **kwargs)

        # 记录操作日志
        if response.status_code == 201:
            rule_name = response.data.get("name", "")
            log_operation(
                request,
                "create",
                "system-manager",
                f"新增数据权限: {rule_name}",
                target_type="group_data_rule",
                target_id=response.data.get("id"),
                target_name=rule_name,
                outcome="success",
            )

        return response

    @HasPermission("data_permission-Edit")
    def update(self, request, *args, **kwargs):
        obj = self.get_object()

        # 校验用户是否有权限访问该规则所属的组
        is_valid, error_response = self._validate_group_permission(request, obj.group_id)
        if not is_valid:
            return error_response

        # 如果请求中包含新的 group_id，也需要校验
        new_group_id = request.data.get("group_id")
        if new_group_id and int(new_group_id) != obj.group_id:
            is_valid, error_response = self._validate_group_permission(request, int(new_group_id))
            if not is_valid:
                return error_response

        rule_id = obj.id

        with transaction.atomic():
            response = super().update(request, *args, **kwargs)
            if response.status_code == 200:
                affected_users = list(UserRule.objects.filter(group_rule_id=rule_id).values("username", "domain"))
                if affected_users:
                    clear_users_permission_cache(affected_users)

        # 记录操作日志
        if response.status_code == 200:
            rule_name = response.data.get("name", "")
            log_operation(
                request,
                "update",
                "system-manager",
                f"编辑数据权限: {rule_name}",
                target_type="group_data_rule",
                target_id=rule_id,
                target_name=rule_name,
                outcome="success",
            )

        return response

    def _catalog_for(self, app):
        try:
            params = {"app": app}
            client = self.get_client(params)
            if client is None:
                return []
            method = getattr(client, "get_module_list", None)
            if method is None:
                return []
            data = method()
        except Exception as exc:
            logger.exception(
                "event=data_rule_catalog_failed failed_stage=get_module_list app=%s error_type=%s",
                app,
                type(exc).__name__,
            )
            return []
        return data if isinstance(data, list) else []

    def _rules_for_save(self, app, rules):
        return fill_unadded_types(rules or {}, self._catalog_for(app))

    def perform_create(self, serializer):
        app = serializer.validated_data.get("app", "")
        rules = self._rules_for_save(app, serializer.validated_data.get("rules"))
        serializer.save(rules=rules)

    def perform_update(self, serializer):
        app = serializer.validated_data.get("app") or getattr(serializer.instance, "app", "")
        if "rules" in serializer.validated_data:
            rules = self._rules_for_save(app, serializer.validated_data.get("rules"))
            serializer.save(rules=rules)
            return
        serializer.save()

    @action(methods=["POST"], detail=True)
    @HasPermission("data_permission-Add")
    def copy(self, request, pk=None):
        source = self.get_object()
        is_valid, error_response = self._validate_group_permission(request, source.group_id)
        if not is_valid:
            return error_response
        app = request.data.get("app", source.app)
        org_id = request.data.get("group_id", source.group_id)
        name = request.data.get("name", "")
        try:
            created = copy_rule(source, app=app, org_id=org_id, name=name)
        except IntegrityError:
            message = self._loader(request).get("error.duplicate_name", "A rule with this name already exists")
            return JsonResponse({"result": False, "message": message}, status=400)
        if created is None:
            return JsonResponse({"result": True, "data": None})
        return JsonResponse({"result": True, "data": GroupDataRuleSerializer(created).data})

    @HasPermission("data_permission-View")
    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        # 按用户有权限的组筛选
        queryset = self._filter_by_accessible_groups(queryset, request.user)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True)
        return JsonResponse({"result": True, "data": serializer.data})

    @action(methods=["GET"], detail=False)
    @HasPermission("data_permission-View")
    def get_app_data(self, request):
        params = request.GET.dict()
        # 记录 app 值（get_client 会从 params 中弹出），用于后续判断是否注入上下文
        app = params.get("app", "")
        if app in {"job", "log", "mlops", "monitor", "ops-analysis", "patch"}:
            try:
                group_id = int(params.get("group_id"))
            except (TypeError, ValueError):
                return JsonResponse({"result": False, "message": self._loader(request).get("error.invalid_group_id")}, status=400)

            is_valid, error_response = self._validate_group_permission(request, group_id)
            if not is_valid:
                return error_response

            if app == "mlops":
                actor_context, error_response = _build_actor_context(request, self.loader)
                if error_response:
                    return error_response
                params["actor_context"] = actor_context
            elif app in {"job", "patch"}:
                user_group_ids = self._get_user_group_ids(request.user)
                params["team"] = [group_id] if user_group_ids is None else sorted(user_group_ids)

        client = self.get_client(params)
        fun, error_response = self._require_catalog_method(request, client, "get_module_data")
        if error_response:
            return error_response
        raw_page = params.get("page", "1")
        raw_page_size = params.get("page_size", "10")
        if raw_page in (None, ""):
            raw_page = "1"
        if raw_page_size in (None, ""):
            raw_page_size = "10"
        try:
            page = int(raw_page)
            page_size = int(raw_page_size)
        except (TypeError, ValueError):
            message = self._loader(request).get("error.invalid_page", "page and page_size must be positive integers")
            return JsonResponse({"result": False, "message": message}, status=400)
        if page < 1 or page_size < 1:
            message = self._loader(request).get("error.invalid_page", "page and page_size must be positive integers")
            return JsonResponse({"result": False, "message": message}, status=400)
        params["page"] = page
        params["page_size"] = page_size
        # 对 CMDB 权限实例查询注入调用方用户上下文，供 NATS handler 构建真实权限 map
        if app == "cmdb":
            user = request.user
            current_team = get_current_team(request)
            try:
                team = int(current_team) if current_team not in (None, "") else None
            except (TypeError, ValueError):
                message = self._loader(request).get("error.invalid_current_team")
                return JsonResponse({"result": False, "message": message}, status=400)
            params["user_info"] = {
                "user": getattr(user, "username", ""),
                "domain": getattr(user, "domain", "domain.com"),
                "team": team,
                "include_children": request.COOKIES.get("include_children", "0") == "1",
            }
        return_data = fun(**params)
        if isinstance(return_data, dict) and not return_data.get("result", True):
            return JsonResponse({"result": False, "message": return_data.get("message", "")}, status=400)
        return JsonResponse({"result": True, "data": return_data})

    @action(methods=["GET"], detail=False)
    @HasPermission("data_permission-View")
    def get_app_module(self, request):
        params = request.GET.dict()
        client = self.get_client(params)
        fun, error_response = self._require_catalog_method(request, client, "get_module_list")
        if error_response:
            return error_response
        return_data = fun()
        for i in return_data:
            translated_name = self.loader.get(i["display_name"]) if self.loader else None
            i["display_name"] = translated_name or i["display_name"]
            if "children" in i:
                for child in i["children"]:
                    translated_child_name = self.loader.get(child["display_name"]) if self.loader else None
                    child["display_name"] = translated_child_name or child["display_name"]
        return JsonResponse({"result": True, "data": return_data})

    @staticmethod
    def get_client(params):
        client_map = {
            "opspilot": OpsPilot,
            "system-manager": SystemMgmt,
            "node": NodeMgmt,
            "monitor": Monitor,
            "log": Log,
            "mlops": MLOps,
            "cmdb": CMDB,
            "ops-analysis": OperationAnalysisRPC,
            "job": JobMgmt,
            "patch": PatchMgmt,
            "alarm": Alerts,
            "apm": Apm,
            "rum": Rum,
            "workflow": WorkflowMgmt,
        }
        client_cls = client_map.get(params.pop("app", None))
        if client_cls is None:
            return None
        return client_cls()

    def _require_catalog_method(self, request, client, method_name):
        loader = self._loader(request)
        if client is None:
            return None, JsonResponse({"result": False, "message": loader.get("error.app_not_found")}, status=400)
        method = getattr(client, method_name, None)
        if method is None:
            return None, JsonResponse({"result": False, "message": loader.get("error.data_object_api_unavailable")}, status=400)
        return method, None
