from copy import deepcopy
from dataclasses import dataclass

from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD, RESOURCE_TYPE_REPORT, RESOURCE_TYPE_SCREEN
from apps.operation_analysis.services.named_option_datasources import expand_widget_manifest_with_named_option_datasources
from apps.operation_analysis.services.network_status_topology_overlay import expand_widget_manifest_with_topology_overlay
from apps.operation_analysis.services.user_messages import oa_message

_CANVAS_TYPE_LABELS = {
    "dashboard": ("messages.canvas_label_dashboard", "仪表盘"),
    "screen": ("messages.canvas_label_screen", "大屏"),
    "report": ("messages.canvas_label_report", "报表"),
}


def canvas_type_label(resource_type: str | None) -> str | None:
    spec = _CANVAS_TYPE_LABELS.get(resource_type or "")
    if spec is None:
        return None
    return oa_message(spec[0], spec[1])


def _dashboard_widgets(items):
    """子网格优先，组本身不渲染。"""
    for item in items:
        if not isinstance(item, dict):
            continue
        children = (item.get("subGridOpts") or {}).get("children")
        if children:
            yield from _dashboard_widgets(children)
        if item.get("itemType") != "group":
            yield item


def _widget_manifest(resource_type, layout):
    if resource_type == RESOURCE_TYPE_DASHBOARD:
        widgets = _dashboard_widgets(layout)
    elif resource_type == RESOURCE_TYPE_SCREEN:
        widgets = layout.get("items") or []
    else:
        widgets = layout.get("sections") or []

    manifest = []
    for item in widgets:
        if not isinstance(item, dict):
            continue
        # 报表只使用 section.id 和 valueConfig。仪表盘、大屏还兼容旧版平铺字段。
        legacy = item if resource_type != RESOURCE_TYPE_REPORT else {}
        widget_id = item.get("id", legacy.get("i"))
        if widget_id is None:
            continue
        config = item.get("valueConfig") or {}
        manifest.append(
            {
                "widget_id": widget_id,
                "widget_type": config.get("chartType", legacy.get("chartType")),
                "datasource_id": config.get("dataSource", legacy.get("dataSource")),
            }
        )
    return manifest


@dataclass(frozen=True)
class CanvasReportAdapter:
    """围绕同一资源生成订阅清单、权限判断和不可变渲染输入。"""

    resource_type: str
    model: type

    def load_resource(self, resource_id: int):
        return self.model.objects.get(pk=resource_id)

    def _layout(self, resource):
        if self.resource_type == RESOURCE_TYPE_DASHBOARD:
            return resource.view_sets or []
        return resource.view_sets if isinstance(resource.view_sets, dict) else {}

    def load_filters(self, resource):
        if self.resource_type == RESOURCE_TYPE_DASHBOARD:
            return deepcopy(resource.filters)
        return deepcopy(self._layout(resource).get("filters") or [])

    def _manifest(self, layout, filters):
        widgets = _widget_manifest(self.resource_type, layout)
        return expand_widget_manifest_with_named_option_datasources(
            expand_widget_manifest_with_topology_overlay(widgets),
            filters=filters,
        )

    def build_manifest(self, resource) -> list[dict]:
        return self._manifest(self._layout(resource), self.load_filters(resource))

    def build_render_snapshot_fields(self, resource) -> dict:
        layout = deepcopy(self._layout(resource))
        filters = self.load_filters(resource)
        return {
            "dashboard_id": resource.id if self.resource_type == RESOURCE_TYPE_DASHBOARD else None,
            "dashboard_name": resource.name,
            "dashboard_updated_at": resource.updated_at,
            "resource_display_label": self.resource_display_label(),
            "view_sets": layout,
            "filters": filters,
            "other": deepcopy(resource.other),
            "widget_manifest": self._manifest(layout, filters),
        }

    def render_route_key(self) -> str:
        return self.resource_type

    def resource_display_label(self) -> str:
        return canvas_type_label(self.resource_type) or _CANVAS_TYPE_LABELS[self.resource_type][1]

    def can_view_resource(self, user, resource, *, team_id: int, include_children: bool = False) -> bool:
        from apps.operation_analysis.services.canvas_report.permissions import can_view_canvas

        return can_view_canvas(user, self.resource_type, resource.id, team_id=team_id, include_children=include_children)

    def terminate_subscriptions_on_delete(self, resource, *, actor: str, actor_domain: str = "") -> int:
        from apps.operation_analysis.services.subscription_service import DashboardSubscriptionService

        return DashboardSubscriptionService.terminate_for_resource_deletion(
            resource_type=self.resource_type,
            resource_id=resource.pk,
            actor=actor,
            actor_domain=actor_domain,
            reason=f"{self.resource_type}_deleted",
        )
