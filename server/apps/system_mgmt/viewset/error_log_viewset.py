from django.http import JsonResponse
from django_filters import rest_framework as filters
from openpyxl import Workbook
from rest_framework import permissions
from rest_framework.decorators import action

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.viewset_utils import LanguageViewSet
from apps.system_mgmt.models import ErrorLog
from apps.system_mgmt.serializers.error_log_serializer import ErrorLogSerializer
from apps.system_mgmt.utils.audit_log_export import AuditLogExportMixin, append_aligned_row, excel_download, write_export_header
from apps.system_mgmt.utils.error_log_presentation import (
    STACK_UNRECORDED,
    UNRECORDED,
    apply_export_mask,
    expand_app_filter_values,
    export_unrecorded,
    present_error_log,
)
from apps.system_mgmt.utils.group_filter_mixin import GroupFilterMixin


class ErrorLogFilter(filters.FilterSet):
    time_start = filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    time_end = filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")
    username = filters.CharFilter(field_name="username", lookup_expr="icontains")
    app = filters.CharFilter(method="filter_app_in")
    module = filters.CharFilter(field_name="module", lookup_expr="icontains")
    keyword = filters.CharFilter(field_name="error_message", lookup_expr="icontains")

    class Meta:
        model = ErrorLog
        fields = ["time_start", "time_end", "username", "app", "module", "keyword"]

    def filter_app_in(self, queryset, name, value):
        if not value:
            return queryset
        app_list = expand_app_filter_values(app.strip() for app in value.split(",") if app.strip())
        if app_list:
            return queryset.filter(app__in=app_list)
        return queryset


class ErrorLogViewSet(AuditLogExportMixin, GroupFilterMixin, LanguageViewSet):
    queryset = ErrorLog.objects.all().order_by("-created_at")
    serializer_class = ErrorLogSerializer
    filterset_class = ErrorLogFilter
    permission_classes = [permissions.IsAuthenticated]

    @HasPermission("error_logs-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        message = self.loader.get("error.detail_not_supported") if self.loader else "不支持详情查询"
        return JsonResponse({"result": False, "message": message}, status=405)

    def create(self, request, *args, **kwargs):
        message = self.loader.get("error.create_not_supported") if self.loader else "不支持手动创建"
        return JsonResponse({"result": False, "message": message}, status=405)

    def update(self, request, *args, **kwargs):
        message = self.loader.get("error.update_not_supported") if self.loader else "不支持修改"
        return JsonResponse({"result": False, "message": message}, status=405)

    def destroy(self, request, *args, **kwargs):
        message = self.loader.get("error.delete_not_supported") if self.loader else "不支持删除"
        return JsonResponse({"result": False, "message": message}, status=405)

    @action(detail=False, methods=["post"])
    @HasPermission("error_logs-View")
    def export_excel(self, request):
        queryset, rejection = self._export_queryset(request)
        if rejection is not None:
            return rejection

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = self._export_label("export.error_log_sheet", "错误日志")
        headers = [
            self._export_label("export.column_time", "时间"),
            self._export_label("export.column_related_user", "关联用户"),
            self._export_label("export.column_business_module", "业务模块"),
            self._export_label("export.column_error_reason", "错误原因"),
            self._export_label("export.column_exception_type", "异常类型"),
            self._export_label("export.column_request_method", "请求方法"),
            self._export_label("export.column_path", "路径"),
            self._export_label("export.column_tech_module", "技术模块"),
            self._export_label("export.column_recorded_error_text", "已记录错误文本"),
            self._export_label("export.column_stack", "堆栈"),
        ]
        write_export_header(sheet, headers, [22, 16, 20, 40, 18, 12, 40, 18, 50, 50])

        unrecorded = self._export_label("outcome.unrecorded", UNRECORDED)
        stack_unrecorded = self._export_label("export.stack_unrecorded", STACK_UNRECORDED)

        for log in queryset:
            presented = present_error_log(
                app=log.app,
                error_message=log.error_message,
                stack_trace=log.stack_trace,
                loader=self.loader,
            )
            row_data = [
                log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "-",
                log.username,
                presented.app_name,
                apply_export_mask(presented.reason) if presented.reason else unrecorded,
                export_unrecorded(presented.exception_type, unrecorded),
                export_unrecorded(presented.method, unrecorded),
                export_unrecorded(presented.path, unrecorded),
                log.module or unrecorded,
                apply_export_mask(presented.recorded_text) if presented.recorded_text else unrecorded,
                apply_export_mask(presented.stack_text) if presented.stack_text else stack_unrecorded,
            ]
            append_aligned_row(sheet, row_data)

        return excel_download(workbook, self._export_label("export.error_log_filename", "错误日志"))
