from django.db.models import Exists, OuterRef
from django_filters import rest_framework as filters
from openpyxl import Workbook
from rest_framework import permissions
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.viewset_utils import LanguageViewSet
from apps.system_mgmt.models import User, UserLoginLog
from apps.system_mgmt.serializers.user_login_log_serializer import UserLoginLogSerializer
from apps.system_mgmt.utils.audit_log_export import AuditLogExportMixin, append_aligned_row, excel_download, write_export_header
from apps.system_mgmt.utils.group_filter_mixin import GroupFilterMixin
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.login_log_utils import format_client_display, format_login_method_display


class UserLoginLogFilter(filters.FilterSet):
    """用户登录日志过滤器"""

    # 登录状态筛选：success/failed
    status = filters.CharFilter(field_name="status", lookup_expr="exact")

    # 用户名筛选：支持精确匹配和模糊匹配
    username = filters.CharFilter(field_name="username", lookup_expr="icontains")

    # 登录时间范围筛选
    login_time_start = filters.DateTimeFilter(field_name="created_at", lookup_expr="gte")
    login_time_end = filters.DateTimeFilter(field_name="created_at", lookup_expr="lte")

    # 源IP筛选
    source_ip = filters.CharFilter(field_name="source_ip", lookup_expr="icontains")

    # 地理位置筛选
    location = filters.CharFilter(field_name="location", lookup_expr="icontains")

    # 操作系统筛选
    os_info = filters.CharFilter(field_name="os_info", lookup_expr="icontains")

    # 浏览器筛选
    browser_info = filters.CharFilter(field_name="browser_info", lookup_expr="icontains")

    class Meta:
        model = UserLoginLog
        fields = [
            "status",
            "username",
            "login_time_start",
            "login_time_end",
            "source_ip",
            "location",
            "os_info",
            "browser_info",
        ]


class UserLoginLogViewSet(AuditLogExportMixin, GroupFilterMixin, LanguageViewSet):
    """
    用户登录日志视图集

    提供登录日志的查询和筛选功能，不支持创建、修改、删除操作
    登录日志由系统自动记录

    继承GroupFilterMixin实现基于current_team的组过滤
    """

    queryset = UserLoginLog.objects.all().order_by("-created_at")
    serializer_class = UserLoginLogSerializer
    filterset_class = UserLoginLogFilter
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = super().get_queryset()
        if not self._include_unassigned_failed_logins():
            return queryset
        unassigned = UserLoginLog.objects.filter(status=UserLoginLog.STATUS_FAILED).exclude(
            Exists(User.objects.filter(username=OuterRef("username"), domain=OuterRef("domain")))
        )
        return (queryset | unassigned).order_by("-created_at")

    def _include_unassigned_failed_logins(self):
        """超管查看内置根组织时，附带对不上任何平台用户的失败登录。"""
        if not getattr(self.request.user, "is_superuser", False):
            return False
        team_id = self._parse_current_team_cookie(self.request)
        return GroupUtils.active_queryset(id=team_id, parent_id=0, is_builtin=True).exists()

    @HasPermission("audit_log-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(detail=False, methods=["get"])
    @HasPermission("audit_log-View")
    def statistics(self, request):
        """
        获取登录日志统计信息

        返回：
        - total: 总登录次数
        - success_count: 成功登录次数
        - failed_count: 失败登录次数
        - success_rate: 成功率
        """
        # 应用过滤器
        queryset = self.filter_queryset(self.get_queryset())

        total = queryset.count()
        success_count = queryset.filter(status=UserLoginLog.STATUS_SUCCESS).count()
        failed_count = queryset.filter(status=UserLoginLog.STATUS_FAILED).count()

        success_rate = round(success_count / total * 100, 2) if total > 0 else 0

        return Response(
            {
                "total": total,
                "success_count": success_count,
                "failed_count": failed_count,
                "success_rate": success_rate,
            }
        )

    @action(detail=False, methods=["post"])
    @HasPermission("audit_log-View")
    def export_excel(self, request):
        """
        导出登录日志为Excel文件

        支持两种导出模式：
        1. 筛选导出：传入筛选条件（与list接口相同）
        2. 指定ID导出：传入 selected_ids 列表

        筛选条件参数：
        - status: 登录状态
        - username: 用户名
        - login_time_start: 开始时间
        - login_time_end: 结束时间
        - source_ip: 来源 IP
        - os_info: 操作系统
        - browser_info: 浏览器

        指定ID参数：
        - selected_ids: ID列表，如 [1, 2, 3]

        行数超过 EXPORT_MAX_ROWS（10000）时返回 400，不截断。

        返回：Excel文件流
        """
        queryset, rejection = self._export_queryset(request)
        if rejection is not None:
            return rejection

        # 创建Excel工作簿
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = self._export_label("export.login_log_sheet", "用户登录日志")

        # 设置表头
        headers = [
            self._export_label("export.column_login_time", "登录时间"),
            self._export_label("export.column_login_account", "账号"),
            self._export_label("export.column_login_method", "登录方式"),
            self._export_label("export.column_client", "客户端"),
            self._export_label("export.column_login_source_ip", "来源 IP"),
            self._export_label("export.column_login_result", "登录结果"),
            self._export_label("export.column_failure_reason", "失败原因"),
        ]

        write_export_header(sheet, headers, [22, 20, 20, 28, 18, 12, 40])

        # 获取状态显示翻译
        status_display_map = {
            UserLoginLog.STATUS_SUCCESS: self.loader.get("status.success") or "成功",
            UserLoginLog.STATUS_FAILED: self.loader.get("status.failed") or "失败",
        }

        # 写入数据
        for log in queryset:
            row_data = [
                log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else "-",
                log.username,
                format_login_method_display(log.login_method, log.used_otp, loader=self.loader),
                format_client_display(log.os_info, log.browser_info, loader=self.loader),
                log.source_ip,
                status_display_map.get(log.status, log.status),
                log.failure_reason or "-",
            ]
            append_aligned_row(sheet, row_data)

        return excel_download(workbook, self._export_label("export.login_log_filename", "用户登录日志"))
