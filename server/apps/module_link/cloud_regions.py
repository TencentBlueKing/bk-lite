"""目标展示和导入共用的云区域目录，未安装节点管理时没有可匹配区域。"""

from django.apps import apps


def cloud_region_names() -> dict[int, str]:
    if not apps.is_installed("apps.node_mgmt"):
        return {}
    from apps.node_mgmt.models import CloudRegion

    return dict(CloudRegion.objects.values_list("id", "name"))


def cloud_region_ids_by_name() -> dict[str, list[int]]:
    """去除名称两端空格，保留歧义供各导入入口按原有格式拒绝。"""
    grouped = {}
    for region_id, name in cloud_region_names().items():
        cleaned = str(name or "").strip()
        if cleaned:
            grouped.setdefault(cleaned, []).append(region_id)
    return grouped
