from django.db import transaction
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.web_utils import WebUtils
from apps.node_mgmt.constants.cloudregion_service import CloudRegionServiceConstants
from apps.node_mgmt.constants.language import LanguageConstants
from apps.node_mgmt.filters.cloud_region import CloudRegionFilter
from apps.node_mgmt.models import Node
from apps.node_mgmt.models.cloud_region import CloudRegion, CloudRegionService
from apps.node_mgmt.operation_log import log_node, succeeded
from apps.node_mgmt.serializers.cloud_region import (
    CloudRegionProxyActivationSerializer,
    CloudRegionProxyAddressSerializer,
    CloudRegionSerializer,
    CloudRegionUpdateSerializer,
)
from apps.node_mgmt.services.cloudregion import RegionService
from apps.system_mgmt.models.operation_log import OperationLog

CLOUD_REGION_EDIT_PERMISSIONS = "cloud_region-Edit,cloud_region_list-Edit,cloud_region_environment-Edit"
CLOUD_REGION_ENVIRONMENT_EDIT_PERMISSIONS = "cloud_region-Edit,cloud_region_environment-Edit"


class CloudRegionViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    mixins.CreateModelMixin,
    GenericViewSet,
):
    queryset = CloudRegion.objects.all()
    serializer_class = CloudRegionSerializer
    filterset_class = CloudRegionFilter
    search_fields = ["name", "introduction"]  # 搜索字段

    def get_queryset(self):
        """优化查询，预加载服务数据"""
        queryset = super().get_queryset()
        if self.action in ["list", "retrieve"]:
            queryset = queryset.prefetch_related("cloudregionservice_set")
        return queryset

    @HasPermission("cloud_region_list-View")
    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        results = serializer.data

        lan = LanguageLoader(app=LanguageConstants.APP, default_lang=request.user.locale)

        for result in results:
            name_key = f"{LanguageConstants.CLOUD_REGION}.{result['name']}.name"
            desc_key = f"{LanguageConstants.CLOUD_REGION}.{result['name']}.description"
            result["display_name"] = lan.get(name_key) or result["name"]
            result["display_introduction"] = lan.get(desc_key) or result["introduction"]

        page = self.paginate_queryset(results)
        if page is not None:
            return self.get_paginated_response(page)

        return Response(results)

    @HasPermission("cloud_region_list-View")
    def retrieve(self, request, *args, **kwargs):
        """获取云区域详情，包含服务状态和多语言字段"""
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        result = serializer.data

        return Response(result)

    @HasPermission(CLOUD_REGION_EDIT_PERMISSIONS)
    @transaction.atomic
    def update(self, request, *args, **kwargs):
        self.serializer_class = CloudRegionUpdateSerializer
        cloud_region_id = kwargs.get("pk")
        cloud_region = self.get_object()

        old_proxy_address = cloud_region.proxy_address if cloud_region else None
        new_proxy_address = request.data.get("proxy_address")
        proxy_address_changed = new_proxy_address is not None and old_proxy_address != new_proxy_address
        if cloud_region.is_default and proxy_address_changed:
            raise BaseAppException("默认云区域由平台统一维护，不支持此操作")
        if proxy_address_changed and cloud_region.cloudregionservice_set.filter(deployed_status=CloudRegionServiceConstants.DEPLOYED).exists():
            raise BaseAppException("已部署云区域请通过代理地址变更流程修改地址")

        response = super().update(request, *args, **kwargs)

        if proxy_address_changed:
            RegionService.sync_proxy_related_env_vars(
                cloud_region_id=cloud_region_id,
                old_proxy_address=old_proxy_address,
                new_proxy_address=response.data["proxy_address"],
            )

        if succeeded(response):
            data = response.data if isinstance(response.data, dict) else {}
            log_node(
                request,
                OperationLog.ACTION_UPDATE,
                "编辑云区域",
                target_type="cloud_region",
                target_id=data.get("id") or cloud_region_id,
                target_name=data.get("name") or cloud_region.name,
                detail={"id": data.get("id") or cloud_region_id},
            )
        return response

    @HasPermission(CLOUD_REGION_EDIT_PERMISSIONS)
    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)

    @HasPermission(CLOUD_REGION_ENVIRONMENT_EDIT_PERMISSIONS)
    @action(methods=["post"], detail=True, url_path="stage_proxy_address")
    def stage_proxy_address(self, request, *args, **kwargs):
        serializer = CloudRegionProxyAddressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cloud_region = RegionService.stage_proxy_address(
            int(kwargs["pk"]),
            serializer.validated_data["proxy_address"],
        )
        log_node(
            request,
            OperationLog.ACTION_EXECUTE,
            "暂存代理地址",
            target_type="cloud_region",
            target_id=cloud_region.id,
            target_name=cloud_region.name,
            detail={"id": cloud_region.id},
        )
        return Response(CloudRegionSerializer(cloud_region).data)

    @HasPermission(CLOUD_REGION_ENVIRONMENT_EDIT_PERMISSIONS)
    @action(methods=["post"], detail=True, url_path="activate_proxy_address")
    def activate_proxy_address(self, request, *args, **kwargs):
        serializer = CloudRegionProxyActivationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cloud_region = RegionService.activate_pending_proxy_address(
            int(kwargs["pk"]),
            confirmed=serializer.validated_data["confirmed"],
        )
        log_node(
            request,
            OperationLog.ACTION_EXECUTE,
            "激活代理地址",
            target_type="cloud_region",
            target_id=cloud_region.id,
            target_name=cloud_region.name,
            detail={"id": cloud_region.id},
        )
        return Response(CloudRegionSerializer(cloud_region).data)

    @HasPermission(CLOUD_REGION_ENVIRONMENT_EDIT_PERMISSIONS)
    @action(methods=["post"], detail=True, url_path="cancel_proxy_address")
    def cancel_proxy_address(self, request, *args, **kwargs):
        cloud_region = RegionService.cancel_pending_proxy_address(int(kwargs["pk"]))
        log_node(
            request,
            OperationLog.ACTION_EXECUTE,
            "取消代理地址",
            target_type="cloud_region",
            target_id=cloud_region.id,
            target_name=cloud_region.name,
            detail={"id": cloud_region.id},
        )
        return Response(CloudRegionSerializer(cloud_region).data)

    @HasPermission("cloud_region-Create")
    def create(self, request, *args, **kwargs):
        self.serializer_class = CloudRegionSerializer
        response = super().create(request, *args, **kwargs)

        if response.status_code == status.HTTP_201_CREATED:
            cloud_region_id = response.data.get("id")

            # 创建成功后，初始化云区域下的服务
            for service_name in CloudRegionServiceConstants.SERVICES:
                CloudRegionService.objects.get_or_create(
                    cloud_region_id=cloud_region_id,
                    name=service_name,
                    defaults={
                        "status": CloudRegionServiceConstants.NOT_DEPLOYED,
                        "description": f"{service_name} 服务",
                    },
                )

            # 创建成功后，初始化云区域下的环境变量（从默认云区域复制）
            RegionService.init_env_vars(cloud_region_id)
            log_node(
                request,
                OperationLog.ACTION_CREATE,
                "新增云区域",
                target_type="cloud_region",
                target_id=cloud_region_id,
                target_name=response.data.get("name") or "",
                detail={"id": cloud_region_id},
            )

        return response

    @HasPermission("cloud_region-Delete")
    def destroy(self, request, *args, **kwargs):
        # 校验云区域下是否存在节点
        cloud_region_id = kwargs.get("pk")
        cloud_region = self.get_object()
        RegionService.ensure_user_managed_region(cloud_region)
        if Node.objects.filter(cloud_region_id=cloud_region_id).exists():
            raise BaseAppException("该云区域下存在节点，无法删除")
        region_id = cloud_region.id
        region_name = cloud_region.name
        response = super().destroy(request, *args, **kwargs)
        if succeeded(response):
            log_node(
                request,
                OperationLog.ACTION_DELETE,
                "删除云区域",
                target_type="cloud_region",
                target_id=region_id,
                target_name=region_name,
                detail={"id": region_id},
            )
        return response

    # @action(methods=["post"], detail=False, url_path="deploy_services")
    # def deploy_services(self, request, *args, **kwargs):
    #     """部署云区域服务的接口，具体实现省略"""
    #     deployed_cloud_services.delay(request.data)
    #     return WebUtils.response_success()

    @HasPermission("cloud_region-DeployCommand,cloud_region_environment-Edit")
    @action(methods=["post"], detail=False, url_path="deploy_command")
    def deploy_command(self, request, *args, **kwargs):
        """
        获取部署云区域服务的命令

        API: POST /deploy_command

        Request Body:
            {
                "cloud_region_id": 1  # 云区域ID（必填，整数）
            }

        Response (200 OK):
            纯文本部署脚本（text/plain）
            - 包含完整的部署命令和配置
            - 可直接在目标环境执行

        Response Headers:
            Content-Type: text/plain; charset=utf-8

        Response (400 Bad Request):
            {
                "error": "Missing cloud_region_id" | "Invalid cloud_region_id" | "Cloud region not found"
            }

        Response (500 Internal Server Error):
            {
                "error": "Webhook configuration missing" | "Failed to generate deploy script"
            }

        Security:
            - 需要适当的用户权限（取决于 ViewSet 配置）
            - 响应脚本可能包含敏感信息（如密码、密钥），应谨慎处理
            - 建议在生产环境中添加额外的权限验证
            - 脚本通过 webhook 服务生成，确保内网安全

        Usage:
            curl -X POST http://server/api/v1/node_mgmt/cloud_regions/deploy_command \
                -H "Content-Type: application/json" \
                -H "Authorization: Bearer <token>" \
                -d '{"cloud_region_id": 1}' | sudo bash

        示例:
            POST /deploy_command
            {
                "cloud_region_id": 1
            }
        """
        # 调用 service 层获取部署脚本
        cloud_region_id = request.data.get("cloud_region_id")
        deploy_script = RegionService.get_deploy_script(request.data)
        log_node(
            request,
            OperationLog.ACTION_EXECUTE,
            "生成云区域部署命令",
            target_type="cloud_region",
            target_id=cloud_region_id or "",
            detail={"cloud_region_id": cloud_region_id},
        )
        return WebUtils.response_success(deploy_script)
