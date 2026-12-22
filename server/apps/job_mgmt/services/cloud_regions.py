"""目标展示和导入共用的云区域目录，未安装节点管理时没有可匹配区域。"""

from django.apps import apps


def cloud_region_names() -> dict[int, str]:
    if not apps.is_installed("apps.node_mgmt"):
        return {}
    from apps.node_mgmt.models import CloudRegion

    return dict(CloudRegion.objects.values_list("id", "name"))
