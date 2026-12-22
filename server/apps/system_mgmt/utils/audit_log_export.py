"""系统管理各类审计日志的导出范围、行数上限和 Excel 样式。

上限写死为 EXPORT_MAX_ROWS。超过上限返回 400，不截断。
"""

from datetime import datetime
from io import BytesIO

from django.http import HttpResponse
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from rest_framework.response import Response

from apps.system_mgmt.utils.i18n import system_mgmt_request_message

EXPORT_MAX_ROWS = 10000


def export_limit_rejection(request, queryset):
    """行数超过 EXPORT_MAX_ROWS 时返回 400；未超过时返回 None，调用方继续生成工作簿。"""
    limit = EXPORT_MAX_ROWS
    count = queryset.count()
    if count <= limit:
        return None
    message = system_mgmt_request_message(
        request,
        "export.too_many_rows",
        limit=limit,
        count=count,
    )
    return Response({"result": False, "message": message}, status=400)


class AuditLogExportMixin:
    def get_http_method_names(self):
        if self.action == "export_excel":
            return ["post", "options"]
        return ["get", "head", "options"]

    def _export_label(self, key, fallback):
        loader = getattr(self, "loader", None)
        if loader is None:
            return fallback
        return loader.get(key) or fallback

    def _export_queryset(self, request):
        """从当前视图的权限范围内筛选。指定 ID 时按原契约忽略其余条件。"""
        selected_ids = request.data.get("selected_ids", [])
        queryset = self.get_queryset()
        if selected_ids:
            queryset = queryset.filter(id__in=selected_ids)
        else:
            filterset = self.filterset_class(request.data, queryset=queryset)
            if not filterset.is_valid():
                return None, Response({"result": False, "message": "Invalid filter parameters", "errors": filterset.errors}, status=400)
            queryset = filterset.qs

        return queryset, export_limit_rejection(request, queryset)


def write_export_header(sheet, headers, widths=()):
    sheet.append(headers)
    fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    alignment = Alignment(horizontal="center", vertical="center")
    for cell in sheet[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = alignment
    for cell, width in zip(sheet[1], widths):
        sheet.column_dimensions[cell.column_letter].width = width


def append_aligned_row(sheet, values):
    # 追加前设置样式，避免写入每行后通过 max_row 扫描之前的全部单元格。
    cells = [Cell(sheet, value=value) for value in values]
    alignment = Alignment(horizontal="left", vertical="center")
    for cell in cells:
        cell.alignment = alignment
    sheet.append(cells)


def excel_download(workbook, name):
    file_stream = BytesIO()
    workbook.save(file_stream)
    filename = f"{name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    response = HttpResponse(file_stream.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
