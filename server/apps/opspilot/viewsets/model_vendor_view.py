from typing import Any

from django.db import models, transaction
from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.platform_scope import bypasses_write_guard
from apps.core.utils.viewset_utils import AuthViewSet, team_access_denied_message
from apps.opspilot.models import EmbedProvider, LLMModel, OCRProvider, RerankProvider
from apps.opspilot.models.model_provider_mgmt import ModelVendor
from apps.opspilot.serializers.model_vendor_serializer import ModelVendorSerializer, ModelVendorTestConnectionSerializer
from apps.opspilot.services.model_vendor_sync_service import ModelVendorSyncService
from apps.opspilot.viewsets.embed_view import EmbedProviderViewSet
from apps.opspilot.viewsets.llm_view import LLMModelViewSet
from apps.opspilot.viewsets.ocr_view import OCRProviderViewSet
from apps.opspilot.viewsets.rerank_view import RerankProviderViewSet
from apps.system_mgmt.utils.operation_log_utils import log_operation


class ModelVendorViewSet(AuthViewSet):
    """ModelVendor 视图集，继承 AuthViewSet 获得 current_team 权限验证"""

    serializer_class = ModelVendorSerializer
    queryset = ModelVendor.objects.all()
    ordering = ("-id",)
    search_fields = ("name", "vendor_type")
    ORGANIZATION_FIELD = "team"  # ModelVendor.team 是 JSONField (list)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) == "destroy":
            return queryset.select_for_update()
        return queryset

    @HasPermission("provide_list-View")
    def list(self, request, *args, **kwargs):
        """重写 list 方法，添加 model_count 统计"""
        # 调用父类的 list 获取权限过滤后的 queryset
        queryset = self.filter_queryset(self.get_queryset())
        filtered_queryset = self.get_queryset_by_permission(request, queryset)

        serializer = self.get_serializer(filtered_queryset.order_by(self.ORDERING_FIELD), many=True)
        return_data = serializer.data

        # 统计每个 vendor 的 model 数量
        vendor_counts = {}
        for provider_model_class in (LLMModel, EmbedProvider, OCRProvider, RerankProvider):
            provider_counts = dict(
                provider_model_class.objects.filter(enabled=True)
                .values("vendor_id")
                .annotate(count=models.Count("id"))
                .values_list("vendor_id", "count")
            )
            for vendor_id, provider_count in provider_counts.items():
                vendor_counts[vendor_id] = vendor_counts.get(vendor_id, 0) + provider_count

        for item in return_data:
            item["model_count"] = vendor_counts.get(item["id"], 0)

        return JsonResponse({"result": True, "data": return_data})

    @HasPermission("provide_list-Add")
    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            vendor_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not vendor_name:
                vendor_name = request.data.get("name", "")
            log_operation(request, "create", "opspilot", f"新增模型供应商: {vendor_name}")
        return response

    @HasPermission("provide_list-Setting")
    def update(self, request, *args, **kwargs):
        response = super().update(request, *args, **kwargs)
        if response.status_code >= 200 and response.status_code < 300:
            vendor_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not vendor_name:
                vendor_name = request.data.get("name", "")
            log_operation(request, "update", "opspilot", f"编辑模型供应商: {vendor_name}")
        return response

    @HasPermission("provide_list-Delete")
    def destroy(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().destroy(request, *args, **kwargs)
        if response.status_code == status.HTTP_204_NO_CONTENT:
            vendor_name = response.data.get("name") if isinstance(response.data, dict) else None
            if not vendor_name:
                vendor_name = request.data.get("name", "")
            log_operation(request, "delete", "opspilot", f"删除模型供应商: {vendor_name}")
        return response

    def _validate_destroy_access(self, request, instance):
        access_error = super()._validate_destroy_access(request, instance)
        if access_error is not None:
            raise PermissionDenied(self.core_loader.get("error.no_permission_delete"))
        if bypasses_write_guard(request.user, "opspilot"):
            return None

        vendor = ModelVendor.objects.filter(pk=instance.pk)
        if not self.get_queryset_by_permission(request, vendor).exists():
            raise PermissionDenied(team_access_denied_message(request, self.loader))

        current_team = self._parse_current_team_cookie(request)
        include_children = request.COOKIES.get("include_children", "0") == "1"
        for viewset_class in (LLMModelViewSet, EmbedProviderViewSet, OCRProviderViewSet, RerankProviderViewSet):
            model_viewset = viewset_class()
            vendor_models = model_viewset.get_queryset().filter(vendor=instance).select_for_update().only("id", "team").order_by("pk")
            if vendor_models and not model_viewset.get_has_permission(
                request.user, vendor_models, current_team, is_list=True, include_children=include_children
            ):
                raise PermissionDenied(self.loader.get("error.vendor_model_delete_denied"))

    @action(methods=["POST"], detail=False)
    @HasPermission("provide_list-Add")
    def test_connection(self, request):
        serializer = ModelVendorTestConnectionSerializer(data=request.data, context={"view": self, "request": request})
        serializer.is_valid(raise_exception=True)
        raw_validated_data = serializer.validated_data
        validated_data: dict[str, Any] = raw_validated_data if isinstance(raw_validated_data, dict) else {}
        api_base = validated_data.get("api_base") or ""
        resolved_api_key = validated_data.get("resolved_api_key") or ""
        protocol_type = validated_data.get("protocol_type") or "openai"
        skip_ssl_verify = validated_data.get("skip_ssl_verify", False)
        vendor_type = validated_data.get("vendor_type") or ""
        locale = getattr(request.user, "locale", "en") or "en"
        try:
            # 测试连接策略：
            # - anthropic vendor type + anthropic protocol: 使用 Anthropic API 验证
            # - deepseek/other + anthropic protocol: 使用 Anthropic 协议验证（但用 deepseek 模型）
            # - 其他情况: 使用 OpenAI /models 端点验证
            if protocol_type == "anthropic":
                if vendor_type == "anthropic":
                    # 真正的 Anthropic 供应商，使用 Claude 模型验证
                    ModelVendorSyncService.test_anthropic_connection(api_base, resolved_api_key, locale=locale, skip_ssl_verify=skip_ssl_verify)
                else:
                    # DeepSeek/other 使用 Anthropic 协议，用 deepseek-chat 模型验证
                    test_model = "deepseek-chat" if vendor_type == "deepseek" else "deepseek-chat"
                    ModelVendorSyncService.test_anthropic_connection(
                        api_base, resolved_api_key, model=test_model, locale=locale, skip_ssl_verify=skip_ssl_verify
                    )
            else:
                ModelVendorSyncService.fetch_models_with_credentials(
                    api_base, resolved_api_key, protocol_type=protocol_type, locale=locale, skip_ssl_verify=skip_ssl_verify
                )
        except Exception as error:
            return JsonResponse({"result": False, "message": str(error)})
        return JsonResponse({"result": True})

    @action(methods=["POST"], detail=True)
    @HasPermission("provide_list-Setting")
    def sync_models(self, request, pk=None):
        vendor = self.get_object()
        locale = getattr(request.user, "locale", "en") or "en"
        try:
            ModelVendorSyncService.sync_vendor_models(vendor, locale=locale)
        except ValueError as error:
            return JsonResponse({"result": False, "message": str(error)})
        except Exception as error:
            return JsonResponse({"result": False, "message": str(error)})
        return JsonResponse({"result": True})
