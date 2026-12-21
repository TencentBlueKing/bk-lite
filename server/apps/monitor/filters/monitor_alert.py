from django_filters import BaseInFilter, CharFilter, FilterSet, IsoDateTimeFromToRangeFilter

from apps.monitor.models.monitor_policy import MonitorAlert
from apps.monitor.services.host_process_index import process_instance_ids_for_host


class CommaSeparatedCharInFilter(BaseInFilter, CharFilter):
    def filter(self, qs, value):
        if value:
            if isinstance(value, list):
                return super().filter(qs, value)
            elif isinstance(value, str):
                values = [v.strip() for v in value.split(",") if v.strip()]
                return super().filter(qs, values)
        return qs


class MonitorAlertFilter(FilterSet):
    monitor_instance_id = CharFilter(field_name="monitor_instance_id", lookup_expr="exact", label="监控实例ID")
    process_host_id = CharFilter(method="filter_process_host_id", label="主机下的进程告警")
    status_in = CommaSeparatedCharInFilter(field_name="status", lookup_expr="in", label="状态")
    level_in = CommaSeparatedCharInFilter(field_name="level", lookup_expr="in", label="告警级别")
    created_at = IsoDateTimeFromToRangeFilter(field_name="created_at", label="创建时间范围")
    content = CharFilter(field_name="content", lookup_expr="icontains", label="告警内容")
    notice_state_in = CommaSeparatedCharInFilter(field_name="notice_state", lookup_expr="in", label="通知结果")

    class Meta:
        model = MonitorAlert
        fields = [
            "monitor_instance_id",
            "process_host_id",
            "status_in",
            "level_in",
            "created_at",
            "content",
            "notice_state_in",
        ]

    def filter_process_host_id(self, queryset, _name, value):
        host_id = str(value or "").strip()
        if not host_id:
            return queryset
        process_ids = process_instance_ids_for_host(host_id)
        if not process_ids:
            return queryset.none()
        return queryset.filter(monitor_instance_id__in=process_ids)
