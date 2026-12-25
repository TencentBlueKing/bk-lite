from django.db import transaction
from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException, ForbiddenException, UnauthorizedException, ValidationAppException
from apps.core.operation_log import OperationAction
from apps.core.utils.current_team_scope import resolve_current_team_data_scope, scope_permission_queryset, validate_assignable_organizations
from apps.core.utils.permission_utils import get_permission_rules, grant_team_ids, permission_for_listed_instance, permission_with_team_operation
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.web_utils import WebUtils
from apps.monitor.constants.permission import PermissionConstants
from apps.monitor.filters.id_filters import filter_positive_int_field
from apps.monitor.filters.monitor_policy import MonitorPolicyFilter, exclude_policy_group_rules
from apps.monitor.models import MonitorObject, PolicyTemplate
from apps.monitor.models.monitor_policy import MonitorPolicy
from apps.monitor.operation_log import batch_summary, log_monitor, log_saved
from apps.monitor.serializers.monitor_policy import MonitorPolicySerializer
from apps.monitor.services import policy_lifecycle
from apps.monitor.services.node_mgmt import InstanceConfigService
from apps.monitor.services.policy import PolicyService
from apps.monitor.services.policy_bulk import build_bulk_policy_payloads, normalize_stored_metric_unit
from apps.monitor.services.policy_dry_run import PolicyDryRunService
from apps.monitor.services.policy_preview import PolicyPreviewService
from apps.monitor.utils.actor_context import build_actor_context as _build_actor_context
from apps.monitor.utils.pagination import parse_page_params
from config.drf.pagination import CustomPageNumberPagination


def _operate_only_permission(permission):
    filtered = permission_with_team_operation(permission, "Operate")
    return {
        **filtered,
        "instance": [item for item in filtered.get("instance", []) if isinstance(item, dict) and "Operate" in item.get("permission", [])],
    }


_BATCH_DELETE_LIMIT = 100
_BATCH_DELETE_OUT_OF_SCOPE = "策略不存在或无权限"
_OPERATE_SCOPED_ACTIONS = {"update", "partial_update", "destroy", "batch_delete"}


def _parse_batch_delete_ids(data):
    if not isinstance(data, list):
        raise ValidationAppException("请求体必须是策略 id 列表")
    if not data:
        raise ValidationAppException("策略 id 列表不能为空")
    if len(data) > _BATCH_DELETE_LIMIT:
        raise ValidationAppException("一次最多删除 100 条策略")
    ids = []
    seen = set()
    for value in data:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValidationAppException("策略 id 必须是正整数")
        if value in seen:
            continue
        seen.add(value)
        ids.append(value)
    return ids


def _batch_delete_failure_reason(exc):
    message = " ".join(str(exc).split()) or exc.__class__.__name__
    if len(message) > 200:
        return message[:200]
    return message


class MonitorPolicyViewSet(viewsets.ModelViewSet):
    queryset = MonitorPolicy.objects.all()
    serializer_class = MonitorPolicySerializer
    filterset_class = MonitorPolicyFilter
    pagination_class = CustomPageNumberPagination

    def _get_monitor_object_id(self):
        request = getattr(self, "request", None)
        if request is not None:
            data = request.data if isinstance(getattr(request, "data", None), dict) else {}
            monitor_object_id = request.query_params.get("monitor_object_id") or data.get("monitor_object") or data.get("monitor_object_id")
            if monitor_object_id not in (None, ""):
                return monitor_object_id

        policy_id = getattr(self, "kwargs", {}).get("pk")
        if policy_id in (None, ""):
            return None
        return MonitorPolicy.objects.filter(id=policy_id).values_list("monitor_object_id", flat=True).first()

    def _get_permission(self, monitor_object_id=None):
        request = self.request
        monitor_object_id = monitor_object_id if monitor_object_id not in (None, "") else self._get_monitor_object_id()
        permission_key = (
            f"{PermissionConstants.POLICY_MODULE}.{monitor_object_id}" if monitor_object_id not in (None, "") else PermissionConstants.POLICY_MODULE
        )
        return get_permission_rules(
            request.user,
            get_current_team(request),
            "monitor",
            permission_key,
            include_children=request.COOKIES.get("include_children", "0") == "1",
        )

    def _get_data_scope(self):
        if not hasattr(self, "_current_team_data_scope"):
            self._current_team_data_scope = resolve_current_team_data_scope(self.request)
        return self._current_team_data_scope

    def _get_effective_permission(self, monitor_object_id=None):
        scope = self._get_data_scope()
        if self.request.user.is_superuser:
            return {"team": list(scope.data_team_ids), "instance": []}
        return self._get_permission(monitor_object_id)

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["data_team_ids"] = self._get_data_scope().data_team_ids
        # 仅列表投影裁剪组织；retrieve/update 需完整 organizations 供编辑回填
        context["filter_organizations"] = getattr(self, "action", None) == "list"
        return context

    def _scope_queryset(self, queryset, permission, scope):
        permitted_qs = scope_permission_queryset(
            MonitorPolicy,
            permission,
            scope,
            team_key="policyorganization__organization__in",
            id_key="id__in",
        )
        return queryset.filter(id__in=permitted_qs.values("id")).distinct()

    def get_queryset(self):
        queryset = super().get_queryset()
        request = getattr(self, "request", None)
        if request is None:
            return queryset

        monitor_object_id = self._get_monitor_object_id()
        # 非法非数字 id（如分类名 Network Device）不得落入 ORM，否则 ValueError → 500
        queryset = filter_positive_int_field(queryset, "monitor_object_id", monitor_object_id)
        queryset = exclude_policy_group_rules(queryset)

        scope = self._get_data_scope()
        permission = self._get_effective_permission(monitor_object_id)
        if not request.user.is_superuser and getattr(self, "action", "") in _OPERATE_SCOPED_ACTIONS:
            permission = _operate_only_permission(permission)
        return self._scope_queryset(queryset, permission, scope)

    def _ensure_target_organizations(self, organizations, actor_context=None):
        validate_assignable_organizations(self.request, organizations)

    def _ensure_template_operate_permission(self, monitor_object_id):
        if self.request.user.is_superuser:
            return
        permission = self._get_effective_permission(monitor_object_id)
        current_team = str(self._get_data_scope().current_team)
        if int(current_team) not in set(grant_team_ids(permission.get("team", []), "Operate")):
            raise BaseAppException("当前项目无策略模板操作权限")

    @action(methods=["get"], detail=True, url_path="scan_instances")
    def scan_instances(self, request, pk=None):
        """覆盖实例和卡点。组内规则也能打开，不走会排除组规则的 get_object。"""
        policy = MonitorPolicy.objects.filter(pk=pk).first()
        if policy is None:
            raise BaseAppException("策略不存在")
        scope = self._get_data_scope()
        permission = self._get_effective_permission(policy.monitor_object_id)
        if not self._scope_queryset(MonitorPolicy.objects.filter(pk=policy.pk), permission, scope).exists():
            raise ForbiddenException("无权限访问该策略")
        from apps.monitor.services.chain_diagnose import scan_instance_page
        from apps.monitor.views.monitor_instance import _monitor_catalog_queryset

        instance_permission = (
            {"team": list(scope.data_team_ids), "instance": []}
            if request.user.is_superuser
            else get_permission_rules(
                request.user,
                scope.current_team,
                "monitor",
                f"{PermissionConstants.INSTANCE_MODULE}.{policy.monitor_object_id}",
                include_children=scope.include_children,
            )
        )
        queryset = _monitor_catalog_queryset(request, instance_permission, scope)
        return WebUtils.response_success(scan_instance_page(policy, queryset))

    def list(self, request, *args, **kwargs):
        permission = self._get_effective_permission(request.query_params.get("monitor_object_id", None))
        queryset = self.filter_queryset(self.get_queryset())

        queryset = queryset.distinct()

        # 获取分页参数
        page, page_size = parse_page_params(request.GET, default_page=1, default_page_size=10)

        # 计算分页的起始位置
        start = (page - 1) * page_size
        end = start + page_size

        # 获取当前页的数据
        page_data = queryset[start:end]

        # 执行序列化
        serializer = self.get_serializer(page_data, many=True)
        results = serializer.data

        # 如果有权限规则，则添加到数据中
        inst_permission_map = {i["id"]: i["permission"] for i in permission.get("instance", [])}

        for instance_info in results:
            instance_info["permission"] = permission_for_listed_instance(
                permission,
                instance_info["id"],
                instance_info.get("organizations") or [],
                inst_permission_map,
            )

        return WebUtils.response_success(dict(count=queryset.count(), items=results))

    @HasPermission("strategy_list-Add")
    def create(self, request, *args, **kwargs):
        self._ensure_target_organizations(request.data.get("organizations", []))
        request.data["created_by"] = request.user.username
        with transaction.atomic():
            response = super().create(request, *args, **kwargs)
            policy_id = response.data["id"]
            policy = MonitorPolicy.objects.filter(id=policy_id).first()
            policy_lifecycle.initialize_policy(
                policy_id, request.data.get("schedule"), request.data.get("organizations", []), enable_alerts=policy.enable_alerts if policy else None
            )
            log_saved(request, response, OperationAction.CREATE, "新增策略", target_type="monitor_policy")
        return response

    @HasPermission("strategy_list-Edit")
    def update(self, request, *args, **kwargs):
        # DRF 的 partial_update 会回调 update。仅由最外层处理策略关联和审计。
        if kwargs.get("partial", False):
            return super().update(request, *args, **kwargs)
        return self._save_policy_update(request, args, kwargs, partial=False)

    @HasPermission("strategy_list-Edit")
    def partial_update(self, request, *args, **kwargs):
        return self._save_policy_update(request, args, kwargs, partial=True)

    def _save_policy_update(self, request, args, kwargs, *, partial):
        policy = self.get_object()
        if not partial or "organizations" in request.data:
            self._ensure_target_organizations(request.data.get("organizations", []))
        request.data["updated_by"] = request.user.username
        policy_id = policy.id

        # 获取策略变更前的 enable 状态和无数据基准语义
        old_enable = policy.enable if policy else None
        old_baseline_state = policy_lifecycle.get_baseline_state(policy)

        with transaction.atomic():
            save = super().partial_update if partial else super().update
            response = save(request, *args, **kwargs)
            updated_policy = MonitorPolicy.objects.filter(id=policy_id).first()

            schedule = request.data.get("schedule")
            if schedule:
                policy_lifecycle.update_or_create_task(policy_id, schedule)
            organizations = request.data.get("organizations")
            if not partial or "organizations" in request.data:
                policy_lifecycle.update_policy_organizations(policy_id, organizations)
            policy_lifecycle.reconcile_policy_alerts(policy, old_baseline_state, updated_policy, request.user.username)

            # 处理 enable 字段变更
            if "enable" in request.data and policy and updated_policy:
                new_enable = updated_policy.enable
                policy_lifecycle.handle_policy_enable_change(policy_id, old_enable, new_enable)
            log_saved(request, response, OperationAction.UPDATE, "编辑策略", target_type="monitor_policy", target_id=policy_id)

        return response

    @HasPermission("strategy_list-Delete")
    def destroy(self, request, *args, **kwargs):
        policy = self.get_object()
        policy_id = policy.id
        policy_name = policy.name
        policy_lifecycle.delete_policy(policy, request.user.username)
        log_monitor(
            request,
            OperationAction.DELETE,
            "删除策略",
            target_type="monitor_policy",
            target_id=policy_id,
            target_name=policy_name,
            detail={"id": policy_id},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(methods=["post"], detail=False, url_path="batch_delete")
    @HasPermission("strategy_list-Delete")
    def batch_delete(self, request):
        ids = _parse_batch_delete_ids(request.data)
        policies_by_id = {policy.id: policy for policy in self.get_queryset().filter(id__in=ids)}
        if set(policies_by_id) != set(ids):
            raise ValidationAppException(_BATCH_DELETE_OUT_OF_SCOPE)

        succeeded_ids = []
        failures = []
        for policy_id in ids:
            try:
                policy_lifecycle.delete_policy(policies_by_id[policy_id], request.user.username)
            except Exception as exc:
                failures.append({"id": policy_id, "reason": _batch_delete_failure_reason(exc)})
            else:
                succeeded_ids.append(policy_id)
        if succeeded_ids:
            log_monitor(
                request,
                OperationAction.DELETE,
                batch_summary("批量删除策略", len(succeeded_ids)),
                target_type="monitor_policy",
                detail={"ids": succeeded_ids, "total": len(succeeded_ids)},
            )
        return WebUtils.response_success(
            {
                "succeeded_ids": succeeded_ids,
                "failed_ids": [item["id"] for item in failures],
                "failures": failures,
            }
        )

    @action(methods=["post"], detail=False, url_path="template")
    def template(self, request):
        data = PolicyService.get_policy_templates(
            request.data["monitor_object_name"],
            organization=self._get_data_scope().current_team,
            plugin_id=request.data.get("plugin_id"),
        )
        return WebUtils.response_success(data)

    @action(methods=["get"], detail=False, url_path="template/monitor_object")
    def template_monitor_object(self, request):
        data = PolicyService.get_policy_templates_monitor_object(organization=self._get_data_scope().current_team)
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="template/save")
    @HasPermission("strategy_list-Edit")
    def save_template(self, request):
        monitor_object_id = request.data.get("monitor_object")
        plugin_id = request.data.get("plugin")
        name = str(request.data.get("name") or "").strip()
        config = request.data.get("config")
        if not monitor_object_id or not plugin_id or not name or not isinstance(config, dict):
            raise BaseAppException("monitor_object、plugin、name 和 config 不能为空")
        organization = self._get_data_scope().current_team
        self._ensure_target_organizations([organization])
        self._ensure_template_operate_permission(monitor_object_id)
        template = PolicyService.create_custom_template(
            organization=organization,
            monitor_object_id=monitor_object_id,
            plugin_id=plugin_id,
            name=name,
            description=request.data.get("description") or "",
            config=config,
            user=request.user,
        )
        log_monitor(
            request,
            OperationAction.CREATE,
            "保存策略模板",
            target_type="policy_template",
            target_id=template.id,
            target_name=template.name,
            detail={"id": template.id},
        )
        return WebUtils.response_success(PolicyService.serialize_template(template))

    @action(methods=["post"], detail=False, url_path="template/update")
    @HasPermission("strategy_list-Edit")
    def update_template(self, request):
        template_key = str(request.data.get("template_key") or "").strip()
        name = str(request.data.get("name") or "").strip()
        config = request.data.get("config")
        if not template_key or not name or not isinstance(config, dict):
            raise BaseAppException("template_key、name 和 config 不能为空")
        organization = self._get_data_scope().current_team
        self._ensure_target_organizations([organization])
        templates = PolicyService.get_selected_templates([template_key], organization)
        self._ensure_template_operate_permission(templates[0].monitor_object_id)
        template, updated_policy_count = PolicyService.update_custom_template(
            organization=organization,
            template_key=template_key,
            name=name,
            description=request.data.get("description") or "",
            config=config,
            user=request.user,
        )
        payload = PolicyService.serialize_template(template)
        payload["updated_policy_count"] = updated_policy_count
        log_monitor(
            request,
            OperationAction.UPDATE,
            "编辑策略模板",
            target_type="policy_template",
            target_id=template.id,
            target_name=template.name,
            detail={"id": template.id, "updated_policy_count": updated_policy_count},
        )
        return WebUtils.response_success(payload)

    @action(methods=["post"], detail=False, url_path="template/import")
    @HasPermission("strategy_list-Edit")
    def import_templates(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise BaseAppException("请选择 ZIP 文件")
        if not str(upload.name).lower().endswith(".zip"):
            raise BaseAppException("只支持 ZIP 文件")
        organization = self._get_data_scope().current_team
        self._ensure_target_organizations([organization])
        result = PolicyService.import_archive(
            upload,
            organization=organization,
            user=request.user,
            overwrite=str(request.data.get("overwrite", "false")).lower() == "true",
            authorize_monitor_object=self._ensure_template_operate_permission,
        )
        log_monitor(request, OperationAction.CREATE, "导入策略模板", target_type="policy_template", detail={})
        return WebUtils.response_success(result)

    @action(methods=["post"], detail=False, url_path="template/export")
    def export_templates(self, request):
        keys = request.data.get("keys") or []
        if not keys:
            raise BaseAppException("请选择要导出的模板")
        archive = PolicyService.export_archive(keys, self._get_data_scope().current_team)
        response = HttpResponse(archive.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="monitor-policy-templates.zip"'
        return response

    @action(methods=["post"], detail=False, url_path="template/bulk_delete")
    @HasPermission("strategy_list-Delete")
    def bulk_delete_templates(self, request):
        keys = request.data.get("keys") or []
        if not keys:
            raise BaseAppException("请选择要删除的模板")
        organization = self._get_data_scope().current_team
        self._ensure_target_organizations([organization])
        templates = PolicyService.get_selected_templates(keys, organization)
        if any(item.template_type == PolicyTemplate.TYPE_BUILTIN for item in templates):
            raise BaseAppException("内置模版不可删除")
        for monitor_object_id in {item.monitor_object_id for item in templates}:
            self._ensure_template_operate_permission(monitor_object_id)
        deleted_count, _ = PolicyTemplate.objects.filter(
            id__in=[item.id for item in templates],
            template_type=PolicyTemplate.TYPE_CUSTOM,
            organization=organization,
        ).delete()
        log_monitor(
            request,
            OperationAction.DELETE,
            batch_summary("批量删除策略模板", len(templates)),
            target_type="policy_template",
            detail={"ids": [item.id for item in templates], "total": len(templates)},
        )
        return WebUtils.response_success({"deleted_count": deleted_count})

    @action(methods=["post"], detail=False, url_path="bulk_create_from_templates")
    @HasPermission("strategy_list-Add")
    def bulk_create_from_templates(self, request):
        monitor_object_id = request.data.get("monitor_object")
        template_keys = request.data.get("template_keys") or []
        templates = request.data.get("templates") or []
        asset_ids = request.data.get("asset_ids") or []
        config = request.data.get("config") or {}
        if not monitor_object_id:
            raise BaseAppException("monitor_object 不能为空")
        if not template_keys and not templates:
            raise BaseAppException("template_keys 不能为空")
        if not asset_ids:
            raise BaseAppException("asset_ids 不能为空")

        if template_keys:
            organization = self._get_data_scope().current_team
            selected = PolicyService.get_selected_templates(template_keys, organization)
            if any(item.monitor_object_id != int(monitor_object_id) for item in selected):
                raise BaseAppException("模板与监控对象不匹配")
            templates = [PolicyService.serialize_template(item) for item in selected]

        permission_error = self.get_bulk_policy_asset_permission_error(monitor_object_id, asset_ids)
        if permission_error:
            return WebUtils.response_401(permission_error)

        assets = self.get_bulk_policy_assets(monitor_object_id, asset_ids)
        enriched_templates = self.enrich_bulk_policy_templates(monitor_object_id, templates)
        payloads = build_bulk_policy_payloads(
            monitor_object_id=int(monitor_object_id),
            templates=enriched_templates,
            assets=assets,
            config=config,
        )
        created = []
        with transaction.atomic():
            for payload in payloads:
                payload["created_by"] = request.user.username
                payload["updated_by"] = request.user.username
                payload["domain"] = getattr(request.user, "domain", "domain.com")
                payload["updated_by_domain"] = getattr(request.user, "domain", "domain.com")
                self._ensure_target_organizations(payload.get("organizations", []))
                serializer = self.get_serializer(data=payload)
                serializer.is_valid(raise_exception=True)
                policy = serializer.save()
                created.append(policy)
                policy_lifecycle.initialize_policy(
                    policy.id, payload["schedule"], payload.get("organizations", []), enable_alerts=policy.enable_alerts
                )
            log_monitor(
                request,
                OperationAction.CREATE,
                batch_summary("从模板批量创建策略", len(created)),
                target_type="monitor_policy",
                detail={"policy_ids": [policy.id for policy in created], "total": len(created)},
            )

        return WebUtils.response_success(
            {
                "created_count": len(created),
                "policy_ids": [policy.id for policy in created],
            }
        )

    def get_bulk_policy_asset_permission_error(self, monitor_object_id, asset_ids):
        from apps.monitor.models.monitor_object import MonitorInstance

        normalized_ids = [str(asset_id) for asset_id in asset_ids if asset_id not in (None, "")]
        request = getattr(self, "request", None)
        if request is None or not normalized_ids:
            return ""

        actor_context = _build_actor_context(request)
        authorized_ids = {
            str(instance_id)
            for instance_id in InstanceConfigService._get_authorized_monitor_instances(
                actor_context,
                monitor_object_id,
                require_operate=False,
            )
            .filter(
                id__in=normalized_ids,
                monitor_object_id=monitor_object_id,
                is_deleted=False,
            )
            .values_list("id", flat=True)
        }
        existing_ids = set(
            MonitorInstance.objects.filter(
                id__in=normalized_ids,
                monitor_object_id=monitor_object_id,
                is_deleted=False,
            ).values_list("id", flat=True)
        )
        unauthorized_ids = sorted(existing_ids - authorized_ids)
        if unauthorized_ids:
            return f"无权限访问指定监控资产: {', '.join(unauthorized_ids)}"
        return ""

    @action(methods=["post"], detail=False, url_path="preview")
    @HasPermission("strategy_list-Add,strategy_list-Edit")
    def preview(self, request):
        payload = dict(request.data)
        PolicyDryRunService.authorize_preview_payload(payload, _build_actor_context(request))
        data = PolicyPreviewService(payload).preview()
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="dry_run")
    @HasPermission("strategy_list-Add,strategy_list-Edit")
    def dry_run(self, request):
        payload = dict(request.data)
        data = PolicyDryRunService(payload, _build_actor_context(request)).run()
        return WebUtils.response_success(data)

    def get_bulk_policy_assets(self, monitor_object_id, asset_ids):
        from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization

        normalized_ids = [str(asset_id) for asset_id in asset_ids if asset_id not in (None, "")]
        if not normalized_ids:
            return []
        instances = list(
            MonitorInstance.objects.filter(
                id__in=normalized_ids,
                monitor_object_id=monitor_object_id,
                is_deleted=False,
            ).values("id")
        )
        found_ids = {item["id"] for item in instances}
        missing_ids = sorted(set(normalized_ids) - found_ids)
        if missing_ids:
            raise BaseAppException(f"监控资产不存在: {', '.join(missing_ids)}")

        request = getattr(self, "request", None)
        if request is not None:
            actor_context = _build_actor_context(request)
            authorized_ids = {
                str(instance_id)
                for instance_id in InstanceConfigService._get_authorized_monitor_instances(
                    actor_context,
                    monitor_object_id,
                    require_operate=False,
                )
                .filter(id__in=normalized_ids)
                .values_list("id", flat=True)
            }
            unauthorized_ids = sorted(set(normalized_ids) - authorized_ids)
            if unauthorized_ids:
                raise UnauthorizedException(f"无权限访问指定监控资产: {', '.join(unauthorized_ids)}")

        org_map = {}
        for instance_id, organization in MonitorInstanceOrganization.objects.filter(monitor_instance_id__in=normalized_ids).values_list(
            "monitor_instance_id", "organization"
        ):
            org_map.setdefault(instance_id, []).append(organization)

        return [
            {
                "instance_id": item["id"],
                "organizations": org_map.get(item["id"], []),
            }
            for item in instances
        ]

    def enrich_bulk_policy_templates(self, monitor_object_id, templates):
        monitor_object = MonitorObject.objects.get(id=monitor_object_id)
        enriched = []
        for template in templates:
            plugin = PolicyService._plugin_from_template_payload(template)
            collect_type = template.get("collect_type") or template.get("plugin_id")
            if plugin is not None and collect_type in (None, ""):
                collect_type = plugin.id
            if template.get("query_condition"):
                enriched.append(
                    {
                        **template,
                        "query_condition": PolicyService._runtime_query_condition(
                            template["query_condition"],
                            monitor_object,
                            plugin=plugin,
                        ),
                        "collect_type": collect_type,
                    }
                )
                continue
            metric_name = template.get("metric_name")
            if not metric_name:
                raise BaseAppException("模板 metric_name 不能为空")
            metric = PolicyService._resolve_runtime_metric(
                monitor_object,
                metric_name,
                plugin=plugin,
            )
            enriched.append(
                {
                    **template,
                    "metric_id": metric.id,
                    "metric_unit": normalize_stored_metric_unit(metric.unit, getattr(metric, "data_type", "") or ""),
                    "collect_type": collect_type or metric.monitor_plugin_id,
                }
            )
        return enriched
