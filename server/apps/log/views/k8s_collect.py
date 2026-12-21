from rest_framework import viewsets
from rest_framework.decorators import action

from apps.core.utils.k8s_daemonset_tolerations import TOLERATIONS_UNSET, extract_request_tolerations
from apps.core.utils.web_utils import WebUtils
from apps.log.operation_log import log_log
from apps.log.services.k8s_collect import K8sLogCollectService
from apps.log.views.collect_config import CollectInstanceViewSet
from apps.rpc.node_mgmt import NodeMgmt
from apps.system_mgmt.models.operation_log import OperationLog


class K8sCollectViewSet(viewsets.ViewSet):
    @staticmethod
    def _normalize_organizations(organizations):
        if not isinstance(organizations, list):
            return None

        normalized = []
        for organization in organizations:
            if isinstance(organization, bool) or not isinstance(organization, (int, str)):
                return None
            try:
                normalized.append(int(organization))
            except ValueError:
                return None
        return normalized

    @action(methods=["get"], detail=False, url_path="cloud_region_list")
    def cloud_region_list(self, request):
        data = NodeMgmt().cloud_region_list()
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="create_instance")
    def create_instance(self, request):
        organizations = request.data.get("organizations", [])
        if not organizations:
            return WebUtils.response_error("organizations is required")

        organizations = self._normalize_organizations(organizations)
        if organizations is None:
            return WebUtils.response_error(error_message="organizations must contain only integer values")

        error_response = CollectInstanceViewSet()._authorize_target_organizations(
            request,
            organizations,
            request.data.get("collect_type_id"),
        )
        if error_response:
            return error_response
        data = K8sLogCollectService.create_k8s_collect_instance({**request.data, "organizations": organizations})
        instance_id = data.get("instance_id") or data.get("id") if isinstance(data, dict) else ""
        log_log(
            request,
            OperationLog.ACTION_CREATE,
            "新建日志 Kubernetes 采集实例",
            target_type="collect_instance",
            target_id=instance_id or "",
            target_name=request.data.get("name") or "",
            detail={"instance_id": instance_id, "collect_type_id": request.data.get("collect_type_id")},
        )
        return WebUtils.response_success(data)

    @action(methods=["post"], detail=False, url_path="generate_install_command")
    def generate_install_command(self, request):
        instances, error_response = CollectInstanceViewSet()._authorize_instances(request, [request.data.get("instance_id")])
        if error_response:
            return error_response
        requested = extract_request_tolerations(request.data)
        if requested is not TOLERATIONS_UNSET:
            K8sLogCollectService.persist_tolerations(instances[0].id, requested)
        command = K8sLogCollectService.generate_install_command(
            instances[0].id,
            request.data.get("cloud_region_id"),
            request.data.get("image_registry_prefix"),
        )
        log_log(
            request,
            OperationLog.ACTION_EXECUTE,
            "生成日志采集安装命令",
            target_type="collect_instance",
            target_id=instances[0].id,
            detail={
                "instance_id": instances[0].id,
                "cloud_region_id": request.data.get("cloud_region_id"),
                "tolerations_updated": requested is not TOLERATIONS_UNSET,
            },
        )
        return WebUtils.response_success(command)

    @action(methods=["get", "post"], detail=False, url_path="collect_setting")
    def collect_setting(self, request):
        if request.method == "GET":
            instance_id = request.query_params.get("instance_id")
            instances, error_response = CollectInstanceViewSet()._authorize_instances(
                request,
                [instance_id],
                required_permission="View",
            )
            if error_response:
                return error_response
            data = K8sLogCollectService.get_setting(instances[0].id)
            return WebUtils.response_success(data)

        instance_id = request.data.get("instance_id")
        cloud_region_id = request.data.get("cloud_region_id")
        if not cloud_region_id:
            return WebUtils.response_error("cloud_region_id is required")
        instances, error_response = CollectInstanceViewSet()._authorize_instances(request, [instance_id])
        if error_response:
            return error_response
        setting = K8sLogCollectService.save_setting(instances[0].id, request.data)
        command = K8sLogCollectService.generate_install_command(
            instances[0].id,
            cloud_region_id,
            request.data.get("image_registry_prefix"),
        )
        log_log(
            request,
            OperationLog.ACTION_UPDATE,
            "保存日志 Kubernetes 采集范围",
            target_type="collect_instance",
            target_id=instances[0].id,
            detail={"instance_id": instances[0].id, "cloud_region_id": cloud_region_id},
        )
        return WebUtils.response_success({**setting, "command": command})

    @action(methods=["post"], detail=False, url_path="check_collect_status")
    def check_collect_status(self, request):
        instances, error_response = CollectInstanceViewSet()._authorize_instances(
            request,
            [request.data.get("instance_id")],
            required_permission="View",
        )
        if error_response:
            return error_response
        success = K8sLogCollectService.check_collect_status(instances[0].id)
        return WebUtils.response_success({"success": success})
