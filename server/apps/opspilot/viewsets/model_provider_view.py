from django_filters import filters
from django_filters.rest_framework import FilterSet

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.viewset_utils import AuthViewSet
from apps.opspilot.utils.vendor_model_mixin import VendorModelMixin


class ProviderFilter(FilterSet):
    name = filters.CharFilter(field_name="name", lookup_expr="icontains")
    enabled = filters.CharFilter(method="filter_enabled")
    vendor = filters.NumberFilter(field_name="vendor_id", lookup_expr="exact")

    @staticmethod
    def filter_enabled(qs, field_name, value):
        if not value:
            return qs
        return qs.filter(enabled=value == "1")


class ModelProviderViewSet(VendorModelMixin, AuthViewSet):
    """向量、重排和 OCR 模型共用供应商查询与操作授权。"""

    filterset_class = ProviderFilter

    @HasPermission("provide_list-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("provide_list-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("provide_list-Setting")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @HasPermission("provide_list-Delete")
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)
