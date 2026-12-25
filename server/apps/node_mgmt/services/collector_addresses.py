"""按采集配置批量读取节点地址字段。"""

from django.db.models import F

from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration


def _node_rows(configs, path):
    return configs.values(
        "id",
        node_id=F(f"{path}__id"),
        node_type=F(f"{path}__node_type"),
        node_ip=F(f"{path}__ip"),
        cloud_region_id=F(f"{path}__cloud_region_id"),
    )


def configuration_address_rows(configs, *, ordered=False):
    """子配置与父配置分别查找，子配置按需稳定节点顺序。"""
    child_ids, base_ids = [], []
    for config_id, is_child in configs:
        (child_ids if is_child else base_ids).append(config_id)
    rows = []
    if child_ids:
        children = _node_rows(ChildConfig.objects.filter(id__in=child_ids), "collector_config__nodes")
        rows.extend(children.order_by("id", "node_id") if ordered else children)
    if base_ids:
        rows.extend(_node_rows(CollectorConfiguration.objects.filter(id__in=base_ids), "nodes"))

    return rows


def configuration_templates(config_ids):
    return CollectorConfiguration.objects.filter(id__in=config_ids).values_list("id", "config_template")
