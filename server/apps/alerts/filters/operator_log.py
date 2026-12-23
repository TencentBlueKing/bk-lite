# -- coding: utf-8 --
from django_filters import CharFilter, FilterSet

from apps.alerts.filters.alert import _created_at_bound
from apps.alerts.models.operator_log import OperatorLog


class OperatorLogModelFilter(FilterSet):
    operator = CharFilter(field_name="operator", lookup_expr="icontains", label="操作人")
    action = CharFilter(field_name="action", lookup_expr="exact", label="操作类型")
    overview = CharFilter(field_name="overview", lookup_expr="icontains", label="操作概述")
    target_id = CharFilter(field_name="target_id", lookup_expr="exact", label="目标ID")
    operator_object = CharFilter(field_name="operator_object", lookup_expr="exact", label="操作对象")
    created_at_after = CharFilter(method="filter_created_at_after", label="创建时间（起始）")
    created_at_before = CharFilter(method="filter_created_at_before", label="创建时间（结束）")

    class Meta:
        model = OperatorLog
        fields = ["operator", "action", "overview", "created_at_after", "created_at_before"]

    def filter_created_at_after(self, qs, field_name, value):
        bound = _created_at_bound(self, value)
        if bound is None:
            return qs
        return qs.filter(created_at__gte=bound)

    def filter_created_at_before(self, qs, field_name, value):
        bound = _created_at_bound(self, value)
        if bound is None:
            return qs
        return qs.filter(created_at__lte=bound)
