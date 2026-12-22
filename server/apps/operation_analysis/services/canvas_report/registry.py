from apps.operation_analysis.models.models import Dashboard, Report, Screen
from apps.operation_analysis.services.canvas_report.base import CanvasReportAdapter
from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD, RESOURCE_TYPE_REPORT, RESOURCE_TYPE_SCREEN


class UnknownCanvasReportType(ValueError):
    """未知或不支持的画布报告资源类型。"""


_ADAPTERS: dict[str, CanvasReportAdapter] = {
    RESOURCE_TYPE_DASHBOARD: CanvasReportAdapter(RESOURCE_TYPE_DASHBOARD, Dashboard),
    RESOURCE_TYPE_SCREEN: CanvasReportAdapter(RESOURCE_TYPE_SCREEN, Screen),
    RESOURCE_TYPE_REPORT: CanvasReportAdapter(RESOURCE_TYPE_REPORT, Report),
}


def get_canvas_report_adapter(resource_type: str) -> CanvasReportAdapter:
    try:
        return _ADAPTERS[resource_type]
    except KeyError as exc:
        raise UnknownCanvasReportType(resource_type) from exc
