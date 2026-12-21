from nats.errors import Error as NatsError
from rest_framework.decorators import action
from rest_framework.viewsets import ViewSet

from apps.core.logger import monitor_logger as logger
from apps.core.utils.current_team_scope import resolve_current_team_data_scope
from apps.core.utils.module_scope import client_id_from_request
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.user_group import normalize_user_group_ids
from apps.core.utils.web_utils import WebUtils
from apps.monitor.models import MonitorPlugin
from apps.monitor.operation_log import credential_id, log_monitor, onboarding_credential_id
from apps.monitor.services.host_deployment import HostDeploymentStatus
from apps.monitor.services.node_mgmt import InstanceConfigService
from apps.monitor.utils.node_selector import merge_node_query_with_selector
from apps.monitor.utils.pagination import parse_page_params
from apps.rpc.node_mgmt import NodeMgmt
from apps.system_mgmt.models.operation_log import OperationLog


def _build_actor_context(request):
    scope = resolve_current_team_data_scope(request)

    return {
        "username": scope.username,
        "domain": scope.domain,
        "current_team": scope.current_team,
        "app": client_id_from_request(request),
        "include_children": scope.include_children,
        "is_superuser": scope.is_superuser,
        "group_list": normalize_user_group_ids(getattr(request.user, "group_list", [])),
        "data_scope": scope,
        "request": request,
    }


class NodeMgmtView(ViewSet):
    @action(methods=["post"], detail=False, url_path="nodes")
    def get_nodes(self, request):
        actor_context = _build_actor_context(request)
        page, page_size = parse_page_params(request.data, default_page=1, default_page_size=10, allow_page_size_all=True)

        organization_ids = sorted(actor_context["data_scope"].data_team_ids)
        query_data = dict(
            cloud_region_id=request.data.get("cloud_region_id", 1),
            organization_ids=organization_ids,
            name=request.data.get("name"),
            ip=request.data.get("ip"),
            os=request.data.get("os"),
            page=page,
            page_size=page_size,
            is_active=request.data.get("is_active"),
            is_manual=request.data.get("is_manual"),
            is_container=request.data.get("is_container"),
            keyword=request.data.get("keyword"),
            permission_data={
                "username": request.user.username,
                "domain": request.user.domain,
                "current_team": actor_context["current_team"],
                "include_children": actor_context["include_children"],
            },
        )
        monitor_plugin_id = request.data.get("monitor_plugin_id")
        if monitor_plugin_id and hasattr(InstanceConfigService, "_get_plugin_node_selector"):
            node_selector = InstanceConfigService._get_plugin_node_selector(monitor_plugin_id)
            query_data = merge_node_query_with_selector(query_data, node_selector)
        plugin = MonitorPlugin.objects.filter(id=monitor_plugin_id).prefetch_related("monitor_object").first() if monitor_plugin_id else None
        is_host_monitoring_plugin = bool(
            plugin and any(HostDeploymentStatus.applies_to(obj.name, plugin.collector, plugin.collect_type) for obj in plugin.monitor_object.all())
        )
        if is_host_monitoring_plugin:
            query_data["sink_child_config"] = HostDeploymentStatus.sink_child_config()
        data = NodeMgmt().node_list(query_data)
        if is_host_monitoring_plugin:
            nodes = data.get("nodes", [])
            try:
                configured_node_ids = HostDeploymentStatus().get_configured_node_ids([node.get("id") for node in nodes])
            except (NatsError, TimeoutError) as error:
                logger.warning(
                    "主机监控接入状态查询失败，节点列表将以不可选状态返回: %s",
                    error,
                )
                data["nodes"] = [{**node, "deployment_state": "unknown"} for node in nodes]
            else:
                data["nodes"] = [
                    {
                        **node,
                        "deployment_state": ("configured" if str(node.get("id")) in configured_node_ids else "available"),
                    }
                    for node in nodes
                ]
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="batch_setting_node_child_config")
    def batch_setting_node_child_config(self, request):
        actor_context = _build_actor_context(request)
        logger.debug(
            "batch_setting_node_child_config called by user=%s, current_team=%s",
            request.user.username,
            get_current_team(request),
        )
        submitted = request.data if isinstance(request.data, dict) else {}
        # 业务会弹掉 configs 上的凭据键，引用必须先取出来。
        ref = onboarding_credential_id(submitted.get("configs"))
        instance_ids = InstanceConfigService.create_monitor_instance_by_node_mgmt(request.data, actor_context)
        created_ids = list(instance_ids or [])
        detail = {"instance_ids": created_ids, "total": len(created_ids)}
        if ref not in ("", None):
            detail["credential_id"] = ref
        log_monitor(
            request,
            OperationLog.ACTION_CREATE,
            "创建监控接入",
            target_type="monitor_instance",
            target_id=created_ids[0] if len(created_ids) == 1 else "",
            detail=detail,
        )
        return WebUtils.response_success(
            {
                "instance_ids": list(instance_ids or []),
                "policy_group_results": list(getattr(instance_ids, "policy_group_results", []) or []),
            }
        )

    @action(methods=["post"], detail=False, url_path="get_instance_asso_config")
    def get_instance_child_config(self, request):
        actor_context = _build_actor_context(request)
        data = InstanceConfigService.get_instance_configs(
            request.data["instance_id"],
            actor_context,
            monitor_plugin_id=request.data.get("monitor_plugin_id"),
            collector=request.data.get("collector"),
            collect_type=request.data.get("collect_type"),
        )
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="get_config_content")
    def get_config_content(self, request):
        actor_context = _build_actor_context(request)
        result = InstanceConfigService.get_config_content(request.data["ids"], actor_context)
        return WebUtils.response_success(result)

    @action(methods=["post"], detail=False, url_path="get_plugin_child_config")
    def get_plugin_child_config(self, request):
        actor_context = _build_actor_context(request)
        result = InstanceConfigService.get_plugin_child_config_content(
            request.data.get("monitor_plugin_id"),
            actor_context,
        )
        return WebUtils.response_success(result)

    @action(methods=["post"], detail=False, url_path="update_instance_collect_config")
    def update_instance_collect_config(self, request):
        from apps.monitor.services.vault_credential.apply import raise_client, update_instance_collect_config
        from apps.monitor.services.vault_credential.errors import VaultCredentialError

        actor_context = _build_actor_context(request)
        payload = request.data if isinstance(request.data, dict) else {}
        ref = credential_id(payload.get("credential"))
        try:
            update_instance_collect_config(payload.get("child"), payload.get("base"), payload.get("credential"), actor_context)
        except VaultCredentialError as exc:
            raise_client(exc)
        child = payload.get("child") if isinstance(payload.get("child"), dict) else {}
        detail = {}
        instance_ref = child.get("instance_id") or child.get("monitor_instance_id")
        if instance_ref not in (None, ""):
            detail["instance_id"] = instance_ref
        if ref not in ("", None):
            detail["credential_id"] = ref
        log_monitor(request, OperationLog.ACTION_UPDATE, "修改采集配置", target_type="monitor_instance", target_id=instance_ref or "", detail=detail)
        return WebUtils.response_success()

    @action(methods=["post"], detail=False, url_path="update_collect_template_configs")
    def update_collect_template_configs(self, request):
        actor_context = _build_actor_context(request)
        from apps.monitor.services.collect_config_update import CollectConfigUpdateService

        result = CollectConfigUpdateService.update_instances(
            request.data.get("instance_ids"),
            request.data.get("monitor_plugin_id"),
            actor_context,
            discard_hand_edited=request.data.get("discard_hand_edited") in (True, 1, "1", "true", "True"),
            force_redispatch=request.data.get("force_redispatch") in (True, 1, "1", "true", "True"),
        )
        instance_ids = request.data.get("instance_ids") if isinstance(request.data, dict) else []
        if not isinstance(instance_ids, list):
            instance_ids = []
        log_monitor(
            request,
            OperationLog.ACTION_UPDATE,
            "按模板更新采集配置",
            target_type="monitor_instance",
            detail={
                "instance_ids": [str(item) for item in instance_ids],
                "total": len(instance_ids),
                "monitor_plugin_id": request.data.get("monitor_plugin_id") if isinstance(request.data, dict) else None,
            },
        )
        return WebUtils.response_success(result)
