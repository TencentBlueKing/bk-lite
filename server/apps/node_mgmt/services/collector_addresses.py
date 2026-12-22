"""从采集配置读取节点地址。只对没有直接 IP 的容器节点按区域补齐。"""

from django.db.models import F

from apps.core.constants import CONTAINER_NODE_TYPE
from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration
from apps.node_mgmt.utils.region_display_ip import as_ip, load_region_display_ips


def _node_rows(configs, path):
    return configs.values(
        "id",
        node_id=F(f"{path}__id"),
        node_type=F(f"{path}__node_type"),
        node_ip=F(f"{path}__ip"),
        cloud_region_id=F(f"{path}__cloud_region_id"),
    )


def collector_addresses(child_ids, base_ids=(), *, ordered=False):
    """逐行返回配置 ID 和展示 IP。需要选取首个地址时按子配置、节点 ID 排序。"""
    rows = []
    if child_ids:
        children = _node_rows(ChildConfig.objects.filter(id__in=child_ids), "collector_config__nodes")
        rows.extend(children.order_by("id", "node_id") if ordered else children)
    if base_ids:
        rows.extend(_node_rows(CollectorConfiguration.objects.filter(id__in=base_ids), "nodes"))

    region_ids = {
        row["cloud_region_id"]
        for row in rows
        if row["node_type"] == CONTAINER_NODE_TYPE and row["cloud_region_id"] not in (None, "") and not as_ip(row["node_ip"])
    }
    region_ips = load_region_display_ips(region_ids)
    for row in rows:
        if row["node_id"] in (None, ""):
            continue
        ip = as_ip(row["node_ip"])
        if not ip and row["node_type"] == CONTAINER_NODE_TYPE:
            ip = as_ip(region_ips.get(row["cloud_region_id"]))
        if ip:
            yield str(row["id"]), ip


def configuration_templates(config_ids):
    return CollectorConfiguration.objects.filter(id__in=config_ids).values_list("id", "config_template")
