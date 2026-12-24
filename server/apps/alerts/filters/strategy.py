# -- coding: utf-8 --
from django_filters import CharFilter, FilterSet

from apps.alerts.filters.alert import _created_at_bound
from apps.alerts.models.alert_operator import AlarmStrategy


class AlarmStrategyModelFilter(FilterSet):
    name = CharFilter(field_name="name", lookup_expr="icontains", label="规则名称")
    created_at_after = CharFilter(method="filter_created_at_after", label="创建时间（起始）")
    created_at_before = CharFilter(method="filter_created_at_before", label="创建时间（结束）")

    class Meta:
        model = AlarmStrategy
        fields = ["name", "created_at_after", "created_at_before"]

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
